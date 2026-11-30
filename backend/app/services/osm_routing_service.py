import heapq
import json
import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.utils.distance import haversine_distance

logger = logging.getLogger("sern.osm_routing")

DEFAULT_GRAPH_PATH = Path(__file__).resolve().parents[1] / "data" / "bengaluru_osm_graph.json"
CACHE_FRESHNESS_HOURS = 24
OVERPASS_ENDPOINT = "https://overpass-api.de/api/interpreter"


class InvalidGraphError(ValueError):
    """Raised when OSM road graph data fails structural or numeric validation."""
    pass


def _is_valid_coord(lat: Any, lon: Any) -> bool:
    if lat is None or lon is None:
        return False
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return False
    if math.isnan(lat_f) or math.isinf(lat_f) or math.isnan(lon_f) or math.isinf(lon_f):
        return False
    return -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0


def validate_graph(graph: Dict[str, Any]) -> Dict[str, Any]:
    """Strictly validate OSM graph nodes, directed/undirected edges, finite weights, and bbox."""
    if not isinstance(graph, dict):
        raise InvalidGraphError("Graph payload must be a dictionary.")

    nodes = graph.get("nodes")
    edges = graph.get("edges")
    if not isinstance(nodes, dict) or not nodes:
        raise InvalidGraphError("OSM graph must contain a non-empty 'nodes' mapping.")
    if not isinstance(edges, list):
        raise InvalidGraphError("OSM graph must contain an 'edges' list.")

    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            raise InvalidGraphError(f"Node '{node_id}' entry is invalid.")
        if not _is_valid_coord(node.get("latitude"), node.get("longitude")):
            raise InvalidGraphError(f"Node '{node_id}' has invalid coordinates.")

    for idx, edge in enumerate(edges):
        if not isinstance(edge, dict):
            raise InvalidGraphError(f"Edge #{idx} must be a dictionary.")
        u = edge.get("u")
        v = edge.get("v")
        if u not in nodes or v not in nodes:
            raise InvalidGraphError(f"Edge '{edge.get('id', idx)}' references unknown node(s) '{u}' -> '{v}'.")

        try:
            dist_km = float(edge["distance_km"])
            speed_kmh = float(edge.get("free_speed_kmh", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidGraphError(f"Edge '{edge.get('id', idx)}' has invalid numeric distance or speed.") from exc

        if math.isnan(dist_km) or math.isinf(dist_km) or dist_km <= 0.0:
            raise InvalidGraphError(f"Edge '{edge.get('id', idx)}' must have finite positive distance_km.")
        if math.isnan(speed_kmh) or math.isinf(speed_kmh) or speed_kmh <= 0.0:
            raise InvalidGraphError(f"Edge '{edge.get('id', idx)}' must have finite positive free_speed_kmh.")

        # Validate edge length cannot be impossibly shorter than endpoint geodesic distance
        straight = haversine_distance(
            float(nodes[u]["latitude"]),
            float(nodes[u]["longitude"]),
            float(nodes[v]["latitude"]),
            float(nodes[v]["longitude"]),
        )
        if dist_km + 0.01 < straight:
            raise InvalidGraphError(
                f"Edge '{edge.get('id', idx)}' distance ({dist_km} km) is less than physical distance ({straight:.3f} km)."
            )

        waypoints = edge.get("waypoints")
        if waypoints is not None:
            if not isinstance(waypoints, list) or len(waypoints) < 2:
                raise InvalidGraphError(f"Edge '{edge.get('id', idx)}' waypoints must contain at least 2 points.")
            for pt in waypoints:
                if not isinstance(pt, (list, tuple)) or len(pt) != 2 or not _is_valid_coord(pt[1], pt[0]):
                    raise InvalidGraphError(f"Edge '{edge.get('id', idx)}' contains invalid [lon, lat] waypoint.")

    return graph


class OSMRoutingService:
    """
    OpenStreetMap road-network Dijkstra routing engine.
    - Never falls back silently to straight-line Haversine when disconnected or outside OSM coverage.
    - Calculates road distance and estimated travel duration separately.
    - Explicitly labels ETAs as estimates when live traffic telemetry is absent.
    """

    _cached_graph: Optional[Dict[str, Any]] = None
    _cache_loaded_at: Optional[datetime] = None
    _cache_path: Path = DEFAULT_GRAPH_PATH
    _live_refresh_error: Optional[str] = None

    @classmethod
    def clear_cache(cls) -> None:
        cls._cached_graph = None
        cls._cache_loaded_at = None

    @classmethod
    def load_graph(cls, graph_path: Optional[Path] = None, force_reload: bool = False) -> Dict[str, Any]:
        target_path = graph_path or cls._cache_path
        if not force_reload and cls._cached_graph is not None and cls._cache_loaded_at is not None:
            if datetime.now(timezone.utc) - cls._cache_loaded_at < timedelta(hours=CACHE_FRESHNESS_HOURS):
                return cls._cached_graph

        if not target_path.exists():
            raise FileNotFoundError(f"OSM road network cache file not found at '{target_path}'.")

        raw = json.loads(target_path.read_text(encoding="utf-8"))
        validated = validate_graph(raw)
        cls._cached_graph = validated
        cls._cache_loaded_at = datetime.now(timezone.utc)
        return validated

    @classmethod
    def get_cache_status(cls) -> Dict[str, Any]:
        loaded = cls._cached_graph is not None
        stale = True
        if cls._cache_loaded_at is not None:
            stale = (datetime.now(timezone.utc) - cls._cache_loaded_at) >= timedelta(hours=CACHE_FRESHNESS_HOURS)
        return {
            "cached": loaded,
            "loaded_at": cls._cache_loaded_at.isoformat() if cls._cache_loaded_at else None,
            "is_cache_stale": stale,
            "source": cls._cached_graph.get("source") if cls._cached_graph else None,
            "region": cls._cached_graph.get("osm_region") if cls._cached_graph else None,
            "coverage_bbox": cls._cached_graph.get("coverage_bbox") if cls._cached_graph else None,
            "node_count": len(cls._cached_graph.get("nodes", {})) if cls._cached_graph else 0,
            "edge_count": len(cls._cached_graph.get("edges", [])) if cls._cached_graph else 0,
            "live_osm_error": cls._live_refresh_error,
        }

    @classmethod
    def refresh_from_overpass(cls, bbox: Tuple[float, float, float, float], timeout_seconds: float = 5.0) -> Dict[str, Any]:
        """Optional live OpenStreetMap Overpass query; fails gracefully when offline."""
        south, west, north, east = bbox
        query = (
            f'[out:json][timeout:{int(timeout_seconds)}];'
            f'way["highway"~"^(motorway|trunk|primary|secondary)$"]({south},{west},{north},{east});'
            f'(._;>;);out body;'
        )
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.post(OVERPASS_ENDPOINT, data={"data": query})
                resp.raise_for_status()
                data = resp.json()
            elements = data.get("elements", [])
            if not elements:
                cls._live_refresh_error = "Overpass returned zero elements."
                return {"refreshed": False, "live_osm_available": False, "error": cls._live_refresh_error}
            cls._live_refresh_error = None
            return {"refreshed": True, "live_osm_available": True, "element_count": len(elements)}
        except Exception as exc:
            cls._live_refresh_error = str(exc)
            logger.warning("Overpass live OSM fetch unavailable (%s); continuing with cached extract.", exc)
            return {"refreshed": False, "live_osm_available": False, "error": cls._live_refresh_error}

    @staticmethod
    def _within_coverage(lat: float, lon: float, graph: Dict[str, Any]) -> bool:
        bbox = graph.get("coverage_bbox")
        if not bbox:
            return True
        return (
            float(bbox["min_lat"]) <= lat <= float(bbox["max_lat"])
            and float(bbox["min_lon"]) <= lon <= float(bbox["max_lon"])
        )

    @staticmethod
    def snap_to_nearest_node(lat: float, lon: float, graph: Dict[str, Any]) -> Tuple[Optional[str], Optional[float]]:
        nodes = graph.get("nodes", {})
        best_id: Optional[str] = None
        min_dist = float("inf")
        for node_id, node in nodes.items():
            d = haversine_distance(lat, lon, float(node["latitude"]), float(node["longitude"]))
            if d < min_dist:
                min_dist = d
                best_id = node_id
        return best_id, (round(min_dist, 4) if best_id else None)

    @staticmethod
    def dijkstra_nodes(
        graph: Dict[str, Any],
        start_node: str,
        end_node: str,
        *,
        optimization: str = "DISTANCE",
        congestion_map: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """Run Dijkstra shortest path cleanly between two graph node IDs."""
        validate_graph(graph)
        nodes = graph["nodes"]
        edges = graph["edges"]

        if start_node not in nodes or end_node not in nodes:
            return {
                "reachable": False,
                "error_code": "NODE_NOT_FOUND",
                "reason": "Start or destination node does not exist in road graph.",
                "path_node_ids": [],
                "edges": [],
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
            }

        if start_node == end_node:
            node = nodes[start_node]
            return {
                "reachable": True,
                "path_node_ids": [start_node],
                "edges": [],
                "graph_distance_km": 0.0,
                "estimated_duration_minutes": 0.0,
                "coordinates": [[float(node["longitude"]), float(node["latitude"])]],
                "road_names": [],
            }

        adj: Dict[str, List[Tuple[str, float, Dict[str, Any]]]] = {nid: [] for nid in nodes}
        cong_map = congestion_map or {}
        opt = (optimization or "DISTANCE").upper()

        def _build_directed_edge(src: str, dst: str, seg: Dict[str, Any], reverse: bool) -> Tuple[str, float, Dict[str, Any]]:
            dist_km = float(seg["distance_km"])
            free_speed = float(seg["free_speed_kmh"])
            src_c = float(cong_map.get(src, 0.0))
            dst_c = float(cong_map.get(dst, 0.0))
            avg_c = max(0.0, min(95.0, (src_c + dst_c) / 2.0))
            effective_speed = max(8.0, free_speed * (1.0 - avg_c / 120.0))
            time_min = (dist_km / effective_speed) * 60.0

            if opt == "DISTANCE":
                weight = dist_km
            elif opt == "FASTEST":
                weight = (dist_km / free_speed) * 60.0
            else:
                penalty = 1.0 + ((avg_c / 100.0) ** 2.0) * 2.5
                weight = time_min * penalty

            waypoints = seg.get("waypoints") or [
                [float(nodes[src]["longitude"]), float(nodes[src]["latitude"])],
                [float(nodes[dst]["longitude"]), float(nodes[dst]["latitude"])],
            ]
            oriented = dict(seg)
            oriented["u"] = src
            oriented["v"] = dst
            oriented["waypoints"] = list(reversed(waypoints)) if reverse else list(waypoints)
            oriented["_effective_speed_kmh"] = effective_speed
            return dst, weight, oriented

        for seg in edges:
            u, v = seg["u"], seg["v"]
            adj[u].append(_build_directed_edge(u, v, seg, reverse=False))
            if not seg.get("oneway", False):
                adj[v].append(_build_directed_edge(v, u, seg, reverse=True))

        # Standard Dijkstra priority queue over node IDs
        dist_cost: Dict[str, float] = {start_node: 0.0}
        parent: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        pq: List[Tuple[float, str]] = [(0.0, start_node)]
        visited = set()

        while pq:
            cost, curr = heapq.heappop(pq)
            if curr in visited:
                continue
            visited.add(curr)
            if curr == end_node:
                break

            for nxt, edge_weight, seg in adj.get(curr, []):
                if nxt in visited:
                    continue
                new_cost = cost + edge_weight
                if new_cost < dist_cost.get(nxt, float("inf")):
                    dist_cost[nxt] = new_cost
                    parent[nxt] = (curr, seg)
                    heapq.heappush(pq, (new_cost, nxt))

        if end_node not in parent:
            return {
                "reachable": False,
                "error_code": "DISCONNECTED_ROAD_NETWORK",
                "reason": f"No connected OSM road path exists between '{start_node}' and '{end_node}'.",
                "path_node_ids": [],
                "edges": [],
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
            }

        # Reconstruct edge sequence from start_node -> end_node
        traversed_edges: List[Dict[str, Any]] = []
        path_nodes: List[str] = [end_node]
        cursor = end_node
        while cursor != start_node:
            prev_node, seg = parent[cursor]
            traversed_edges.append(seg)
            path_nodes.append(prev_node)
            cursor = prev_node
        traversed_edges.reverse()
        path_nodes.reverse()

        # Calculate road distance and travel duration independently from traversed graph edges
        road_dist_km = sum(float(e["distance_km"]) for e in traversed_edges)
        duration_min = sum((float(e["distance_km"]) / float(e["_effective_speed_kmh"])) * 60.0 for e in traversed_edges)

        coords: List[List[float]] = []
        road_names: List[str] = []
        for seg in traversed_edges:
            if seg.get("name") and seg["name"] not in road_names:
                road_names.append(seg["name"])
            for pt in seg["waypoints"]:
                lon_v, lat_v = float(pt[0]), float(pt[1])
                if not coords or abs(coords[-1][0] - lon_v) > 1e-6 or abs(coords[-1][1] - lat_v) > 1e-6:
                    coords.append([lon_v, lat_v])

        return {
            "reachable": True,
            "path_node_ids": path_nodes,
            "edges": [{"id": e.get("id"), "u": e["u"], "v": e["v"], "name": e.get("name"), "distance_km": float(e["distance_km"])} for e in traversed_edges],
            "graph_distance_km": round(road_dist_km, 3),
            "estimated_duration_minutes": round(duration_min, 2),
            "coordinates": coords,
            "road_names": road_names,
        }

    @classmethod
    def calculate_route(
        cls,
        origin_lat: Any,
        origin_lon: Any,
        dest_lat: Any,
        dest_lon: Any,
        *,
        graph: Optional[Dict[str, Any]] = None,
        congestion_map: Optional[Dict[str, float]] = None,
        live_traffic_available: bool = False,
        optimization: str = "DISTANCE",
    ) -> Dict[str, Any]:
        """Compute road-network Dijkstra route between two geographic coordinates without straight-line fallback."""
        if not (_is_valid_coord(origin_lat, origin_lon) and _is_valid_coord(dest_lat, dest_lon)):
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "error_code": "INVALID_COORDINATES",
                "reason": "Origin or destination coordinates are missing or out of valid bounds.",
                "distance_km": None,
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
                "eta_is_estimate": True,
                "eta_label": "ETA unavailable (invalid coordinates)",
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        o_lat, o_lon = float(origin_lat), float(origin_lon)
        d_lat, d_lon = float(dest_lat), float(dest_lon)

        try:
            active_graph = validate_graph(graph) if graph is not None else cls.load_graph()
        except Exception as exc:
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "error_code": "OSM_DATA_UNAVAILABLE",
                "reason": f"OSM road network data is unavailable or invalid: {exc}",
                "distance_km": None,
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
                "eta_is_estimate": True,
                "eta_label": "ETA unavailable (OSM graph unavailable)",
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        max_snap_km = float(active_graph.get("max_snap_distance_km", 8.0))
        if not (cls._within_coverage(o_lat, o_lon, active_graph) and cls._within_coverage(d_lat, d_lon, active_graph)):
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "error_code": "OUTSIDE_COVERAGE_AREA",
                "reason": "Coordinates fall outside the cached OSM road-network geographic coverage area.",
                "distance_km": None,
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
                "eta_is_estimate": True,
                "eta_label": "ETA unavailable (outside OSM road coverage)",
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        start_node, snap_origin_km = cls.snap_to_nearest_node(o_lat, o_lon, active_graph)
        end_node, snap_dest_km = cls.snap_to_nearest_node(d_lat, d_lon, active_graph)
        if not start_node or not end_node or snap_origin_km is None or snap_dest_km is None or snap_origin_km > max_snap_km or snap_dest_km > max_snap_km:
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "error_code": "OUTSIDE_SNAP_RADIUS",
                "reason": f"Origin or destination is more than {max_snap_km} km from the nearest routable OSM road node.",
                "distance_km": None,
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
                "eta_is_estimate": True,
                "eta_label": "ETA unavailable (no nearby road node)",
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        dijkstra_res = cls.dijkstra_nodes(
            active_graph,
            start_node,
            end_node,
            optimization=optimization,
            congestion_map=congestion_map,
        )
        if not dijkstra_res["reachable"]:
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "error_code": dijkstra_res["error_code"],
                "reason": dijkstra_res["reason"],
                "distance_km": None,
                "graph_distance_km": None,
                "estimated_duration_minutes": None,
                "eta_is_estimate": True,
                "eta_label": "ETA unavailable (disconnected road network)",
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        graph_dist_km = float(dijkstra_res["graph_distance_km"])
        connector_km = round(snap_origin_km + snap_dest_km, 3)
        total_dist_km = round(graph_dist_km + connector_km, 2)

        # Connector access/egress estimated independently at 30 km/h urban access speed
        connector_min = (connector_km / 30.0) * 60.0
        total_duration_min = round(max(0.5, float(dijkstra_res["estimated_duration_minutes"]) + connector_min), 1)

        coords: List[List[float]] = [[o_lon, o_lat]]
        for pt in dijkstra_res["coordinates"]:
            if abs(coords[-1][0] - pt[0]) > 1e-6 or abs(coords[-1][1] - pt[1]) > 1e-6:
                coords.append(pt)
        if abs(coords[-1][0] - d_lon) > 1e-6 or abs(coords[-1][1] - d_lat) > 1e-6:
            coords.append([d_lon, d_lat])

        leaflet_latlngs = [[pt[1], pt[0]] for pt in coords]
        eta_is_estimate = not live_traffic_available
        eta_label = (
            "Estimated travel time (live traffic telemetry)"
            if live_traffic_available
            else "Estimated travel time (live traffic unavailable)"
        )

        return {
            "route_available": True,
            "status": "AVAILABLE",
            "error_code": None,
            "reason": None,
            "source": active_graph.get("source", "OSM_CACHED_EXTRACT"),
            "attribution": active_graph.get("attribution", "© OpenStreetMap contributors"),
            "distance_km": total_dist_km,
            "graph_distance_km": round(graph_dist_km, 3),
            "snap_connector_km": connector_km,
            "estimated_duration_minutes": total_duration_min,
            "eta_is_estimate": eta_is_estimate,
            "eta_basis": "LIVE_TRAFFIC" if live_traffic_available else "OSM_SPEED_LIMIT_ESTIMATE",
            "eta_label": eta_label,
            "path_node_ids": dijkstra_res["path_node_ids"],
            "edges": dijkstra_res["edges"],
            "road_names": dijkstra_res["road_names"],
            "route_geometry": {
                "type": "LineString",
                "coordinates": coords,
            },
            "leaflet_latlngs": leaflet_latlngs,
        }

    @classmethod
    def calculate_mission_route(
        cls,
        *,
        ambulance_lat: Any,
        ambulance_lon: Any,
        incident_lat: Any,
        incident_lon: Any,
        hospital_lat: Any,
        hospital_lon: Any,
        graph: Optional[Dict[str, Any]] = None,
        congestion_map: Optional[Dict[str, float]] = None,
        live_traffic_available: bool = False,
        optimization: str = "DISTANCE",
    ) -> Dict[str, Any]:
        leg_to_scene = cls.calculate_route(
            ambulance_lat,
            ambulance_lon,
            incident_lat,
            incident_lon,
            graph=graph,
            congestion_map=congestion_map,
            live_traffic_available=live_traffic_available,
            optimization=optimization,
        )
        if not leg_to_scene["route_available"]:
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "failed_leg": "AMBULANCE_TO_INCIDENT",
                "error_code": leg_to_scene["error_code"],
                "reason": leg_to_scene["reason"],
                "leg_to_scene": leg_to_scene,
                "leg_to_hospital": None,
                "total_distance_km": None,
                "total_estimated_duration_minutes": None,
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        leg_to_hospital = cls.calculate_route(
            incident_lat,
            incident_lon,
            hospital_lat,
            hospital_lon,
            graph=graph,
            congestion_map=congestion_map,
            live_traffic_available=live_traffic_available,
            optimization=optimization,
        )
        if not leg_to_hospital["route_available"]:
            return {
                "route_available": False,
                "status": "UNAVAILABLE",
                "failed_leg": "INCIDENT_TO_HOSPITAL",
                "error_code": leg_to_hospital["error_code"],
                "reason": leg_to_hospital["reason"],
                "leg_to_scene": leg_to_scene,
                "leg_to_hospital": leg_to_hospital,
                "total_distance_km": None,
                "total_estimated_duration_minutes": None,
                "route_geometry": None,
                "leaflet_latlngs": [],
            }

        combined_coords = list(leg_to_scene["route_geometry"]["coordinates"])
        for pt in leg_to_hospital["route_geometry"]["coordinates"][1:]:
            if abs(combined_coords[-1][0] - pt[0]) > 1e-6 or abs(combined_coords[-1][1] - pt[1]) > 1e-6:
                combined_coords.append(pt)

        return {
            "route_available": True,
            "status": "AVAILABLE",
            "failed_leg": None,
            "error_code": None,
            "reason": None,
            "source": leg_to_scene["source"],
            "attribution": leg_to_scene["attribution"],
            "leg_to_scene": leg_to_scene,
            "leg_to_hospital": leg_to_hospital,
            "total_distance_km": round(leg_to_scene["distance_km"] + leg_to_hospital["distance_km"], 2),
            "total_graph_distance_km": round(leg_to_scene["graph_distance_km"] + leg_to_hospital["graph_distance_km"], 3),
            "total_estimated_duration_minutes": round(
                leg_to_scene["estimated_duration_minutes"] + leg_to_hospital["estimated_duration_minutes"], 1
            ),
            "eta_is_estimate": leg_to_scene["eta_is_estimate"],
            "eta_label": leg_to_scene["eta_label"],
            "route_geometry": {"type": "LineString", "coordinates": combined_coords},
            "leaflet_latlngs": [[pt[1], pt[0]] for pt in combined_coords],
        }
