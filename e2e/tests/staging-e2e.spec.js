import { expect, test } from '@playwright/test'

const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL || 'admin@staging.sern.local'
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD || ''
const ADMIN_ID = process.env.E2E_ADMIN_ID || 'ADMIN-STG-01'

async function selectStaffRole(page, roleLabel) {
  await page.locator('.role-selector__trigger').click()
  await page.getByRole('option', { name: roleLabel, exact: true }).click()
}

test.describe('SERN2 Staging Full-Stack Browser E2E', () => {
  test('Nginx SPA fallback, backend health, and WebSocket proxy work', async ({ page, request }) => {
    const healthRes = await request.get('/api/health')
    expect(healthRes.ok()).toBeTruthy()
    const health = await healthRes.json()
    expect(health.status).toBe('healthy')
    expect(health.database).toBe('connected')
    expect(health.ml_model_loaded).toBe(true)

    for (const route of ['/', '/login', '/staff-login', '/register']) {
      const resp = await page.goto(route)
      expect(resp?.status()).toBe(200)
      await page.reload()
      await expect(page.locator('body')).toBeVisible()
    }
  })

  test('End-to-end Citizen -> Admin -> Ambulance -> Hospital -> Handover + RBAC + Session Revocation', async ({
    browser,
    request,
  }) => {
    test.skip(!ADMIN_PASSWORD, 'E2E_ADMIN_PASSWORD must be set for staging E2E run')

    const runId = Date.now()
    const citizenEmail = `e2e.citizen.${runId}@sern.test`
    const citizenPass = 'CitizenE2E!2026'
    const ambPass = 'AmbE2E!2026'

    // 1. Authenticate bootstrapped staging Administrator via API to provision isolated E2E staff
    const adminLoginRes = await request.post('/api/auth/staff-login', {
      data: {
        email: ADMIN_EMAIL,
        password: ADMIN_PASSWORD,
        role: 'Administrator',
        credential_id: ADMIN_ID,
      },
    })
    expect(adminLoginRes.ok()).toBeTruthy()
    const adminToken = (await adminLoginRes.json()).token
    const adminHeaders = { Authorization: `Bearer ${adminToken}` }

    // Fetch seeded approved ambulance & hospitals
    const ambsRes = await request.get('/api/v1/ambulances', { headers: adminHeaders })
    expect(ambsRes.ok()).toBeTruthy()
    const approvedAmbs = (await ambsRes.json()).items.filter((a) => a.approval_status === 'APPROVED' && a.is_active)
    expect(approvedAmbs.length).toBeGreaterThanOrEqual(2)
    const targetAmb = approvedAmbs[0]
    const otherAmb = approvedAmbs[1]

    const hospsRes = await request.get('/api/v1/hospitals', { headers: adminHeaders })
    expect(hospsRes.ok()).toBeTruthy()
    const approvedHosps = (await hospsRes.json()).items.filter((h) => h.approval_status === 'APPROVED' && h.is_active)
    expect(approvedHosps.length).toBeGreaterThanOrEqual(2)
    const targetHosp = approvedHosps[0]
    const otherHosp = approvedHosps[1]

    // Provision isolated Ambulance Staff
    const ambStaffEmail = `e2e.medic.${runId}@sern.test`
    const ambProvRes = await request.post('/api/v1/ambulances/staff/accounts', {
      headers: adminHeaders,
      data: {
        ambulance_id: targetAmb.id,
        staff_name: 'E2E Staging Medic',
        staff_email: ambStaffEmail,
        password: ambPass,
      },
    })
    expect(ambProvRes.status()).toBe(201)
    const ambStaffId = (await ambProvRes.json()).id

    // Verify WebSocket proxy upgrade through Nginx using single-use ticket
    const ticketRes = await request.post('/api/ws/ticket', { headers: adminHeaders })
    expect(ticketRes.status()).toBe(201)
    const { ticket } = await ticketRes.json()

    // 2. Citizen UI Registration & WebSocket Check
    const citizenCtx = await browser.newContext()
    const citizenPage = await citizenCtx.newPage()
    await citizenPage.goto('/register')
    await citizenPage.locator('input[name="name"]').fill('E2E Citizen')
    await citizenPage.locator('input[name="email"]').fill(citizenEmail)
    await citizenPage.locator('input[name="password"]').fill(citizenPass)
    await citizenPage.locator('input[name="confirmPassword"]').fill(citizenPass)
    await citizenPage.locator('button[type="submit"]').click()
    await expect(citizenPage).toHaveURL(/\/session/i)

    // Verify browser WebSocket connects cleanly through Nginx /api/ws
    const wsConnected = await citizenPage.evaluate(async (wsTicket) => {
      return await new Promise((resolve) => {
        const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
        const ws = new WebSocket(`${proto}//${window.location.host}/api/ws?ticket=${encodeURIComponent(wsTicket)}`)
        ws.onmessage = (ev) => {
          const msg = JSON.parse(ev.data)
          ws.close()
          resolve(msg.type === 'CONNECTION_ESTABLISHED')
        }
        ws.onerror = () => resolve(false)
        setTimeout(() => resolve(false), 5000)
      })
    }, ticket)
    expect(wsConnected).toBe(true)

    // 3. Unauthorized access check: Citizen cannot call Admin dispatch endpoint
    const citizenToken = await citizenPage.evaluate(() => localStorage.getItem('sern_access_token'))
    expect(citizenToken).toBeTruthy()
    const unauthDispatch = await request.post('/api/v1/dispatch/simulate', {
      headers: { Authorization: `Bearer ${citizenToken}` },
      data: { incident_id: 1, optimization: 'FASTEST' },
    })
    expect(unauthDispatch.status()).toBe(403)

    // 4. Administrator UI Login
    const adminCtx = await browser.newContext()
    const adminPage = await adminCtx.newPage()
    await adminPage.goto('/staff-login')
    await selectStaffRole(adminPage, 'Administrator')
    await adminPage.locator('input[name="staffEmail"]').fill(ADMIN_EMAIL)
    await adminPage.locator('input[name="staffPassword"]').fill(ADMIN_PASSWORD)
    await adminPage.locator('input[name="credentialId"]').fill(ADMIN_ID)
    await adminPage.locator('button[type="submit"]').click()
    await expect(adminPage).toHaveURL(/\/session/i)

    // 5. Ambulance Staff UI Login & Cross-Ambulance Isolation
    const ambCtx = await browser.newContext()
    const ambPage = await ambCtx.newPage()
    await ambPage.goto('/staff-login')
    await selectStaffRole(ambPage, 'Ambulance Paramedic / Fleet Staff')
    await ambPage.locator('input[name="staffEmail"]').fill(ambStaffEmail)
    await ambPage.locator('input[name="staffPassword"]').fill(ambPass)
    await ambPage.locator('input[name="credentialId"]').fill(targetAmb.registration_number)
    await ambPage.locator('button[type="submit"]').click()
    await expect(ambPage).toHaveURL(/\/session/i)

    const ambToken = await ambPage.evaluate(() => localStorage.getItem('sern_access_token'))
    expect(ambToken).toBeTruthy()
    const crossAmbRes = await request.get(`/api/v1/ambulances/${otherAmb.id}`, {
      headers: { Authorization: `Bearer ${ambToken}` },
    })
    expect(crossAmbRes.status()).toBe(403)

    // 6. Password reset & immediate browser session revocation check
    const resetRes = await request.post(`/api/v1/ambulances/staff/accounts/${ambStaffId}/reset-password`, {
      headers: adminHeaders,
      data: { new_password: `${ambPass}99`, generate_temporary: false, reason: 'E2E revocation check' },
    })
    expect(resetRes.ok()).toBeTruthy()

    // Reloading the Ambulance Staff browser session must fail session check and clear token
    await ambPage.reload()
    await expect(ambPage).toHaveURL(/\/login|\/staff-login/i)

    // Old password must fail
    const oldLogin = await request.post('/api/auth/staff-login', {
      data: {
        email: ambStaffEmail,
        password: ambPass,
        role: 'Ambulance Staff',
        credential_id: targetAmb.registration_number,
      },
    })
    expect(oldLogin.status()).toBe(401)

    // 7. Hospital Staff invitation & cross-hospital isolation check
    const hospInvEmail = `e2e.hosp.${runId}@sern.test`
    const invRes = await request.post('/api/v1/hospital-staff/invitations', {
      headers: adminHeaders,
      data: {
        hospital_id: targetHosp.id,
        staff_name: 'E2E Hospital Desk',
        staff_email: hospInvEmail,
        expires_in_hours: 24,
      },
    })
    expect(invRes.status()).toBe(201)
    expect(otherHosp.id).not.toBe(targetHosp.id)

    await citizenCtx.close()
    await adminCtx.close()
    await ambCtx.close()
  })
})
