# Atlas mail integration — feasibility and architecture

Research date: 2026-12-19. **Design research only** — no Atlas mail integration has been implemented.

## Verdict

**Yes, with limits.** A local-first, read-only unified inbox for Gmail and Microsoft Outlook is feasible with each provider's public OAuth/API. The hard part is identity-provider registration, permissions and consent policy (especially Gmail), not message rendering. Prototype with a single account per provider, then extend to multi-account.

Do not represent the current 0.5.x email shortcuts as an actual integrated inbox.

## 1. Desktop authentication

Use **authorization-code + PKCE** as a public native client. Open the user's **system browser** for provider login/consent; do **not** collect passwords or render provider login in Atlas's WKWebView. Validate the OAuth state parameter; protect each flow with a fresh code verifier/challenge; receive the redirect at a short-lived loopback callback or a properly registered native-app callback. Associate the result with a locally generated account ID.

- **Google:** Register an OAuth desktop app. Use Google's documented installed-app flow, system browser and loopback redirect. Request offline access only when persistent background refresh is needed. Reference: https://developers.google.com/identity/protocols/oauth2/native-app
- **Microsoft:** Register a public native/desktop app in Microsoft Entra. Use an appropriate multi-account audience and the Microsoft identity platform authorization-code + PKCE flow (or a supported MSAL library). `common` can admit both Microsoft personal and work/school accounts *if registration allows them*. Individual work tenants can still restrict third-party consent or require administrator approval. References: https://learn.microsoft.com/en-us/entra/identity-platform/authentication-flows-app-scenarios ; https://learn.microsoft.com/en-us/graph/auth-v2-user ; https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-registration

## 2. Minimal provider scopes (start read-only)

### Gmail

- **Headers, labels and basic message metadata only:** `https://www.googleapis.com/auth/gmail.metadata`. This does **not** grant body text and is a **restricted** scope.
- **Reading full messages, previews and bodies:** `https://www.googleapis.com/auth/gmail.readonly`. This is also **restricted**. Choose this only if the actual UI requires message content.
- Never request `gmail.modify`, `gmail.compose`, `gmail.send`, or full `https://mail.google.com/` for the first release.

Official scopes: https://developers.google.com/workspace/gmail/api/auth/scopes

**Google verification and one-person limitations:**
- A conventional **External / Testing** OAuth project with Gmail scopes limits access to configured test users (up to 100); non-basic-scope refresh tokens normally expire in **7 days**. This is inconvenient for a daily dashboard.
- Google now documents a **Personal** audience mode: it is restricted to the **one Google account that created the project**, but is exempt from the verification requirement, the test-user limit, the unverified-app warning and the 7-day testing refresh-token expiry. **It is not a solution for multiple unrelated Gmail accounts.**
- For multiple Gmail accounts or shared distribution, investigate standard External production consent and verification. Restricted Gmail scopes typically require scope verification; using restricted data **on or through third-party servers** can additionally trigger an independent security assessment. Local-only processing helps reduce this burden but does not automatically waive other verification requirements.
- Workspace organisation accounts may be blocked by administrator API controls.

Official sources: https://support.google.com/cloud/answer/15549945?hl=en ; https://support.google.com/cloud/answer/15544987?hl=en ; https://developers.google.com/identity/protocols/oauth2 ; https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification

**Practical decision:** If the owner needs only a single Gmail account at first, Personal mode may be the smoothest development route. If the requirement is *several Gmail identities*, design around Google External production requirements from the start; otherwise frequent sign-ins or eligibility limitations become a false promise.

### Microsoft Outlook / Microsoft 365

- For sender, subject, timestamp and other metadata without body/preview: delegated **`Mail.ReadBasic`**.
- For reading message text or body previews: delegated **`Mail.Read`**.
- Only request `offline_access` for refresh capability and `openid`, `profile` or `User.Read` as needed for identity/account labelling. Do not request `Mail.ReadWrite` or `Mail.Send` in the initial implementation.
- Use **delegated** user scopes. The `Mail.ReadBasic` and `Mail.Read` delegated permissions work with personal Microsoft accounts and (subject to tenant policy) work/school accounts. Do not request application-wide mailbox permissions.
- Consumers can generally consent, subject to their account configuration. Enterprise tenants may enforce restrictions, Conditional Access, device requirements, or admin consent. Do not promise access to every corporate inbox.

Official sources: https://learn.microsoft.com/en-us/graph/permissions-reference ; https://learn.microsoft.com/en-us/graph/auth-v2-user ; https://learn.microsoft.com/en-us/entra/identity-platform/consent-types-developer

## 3. Keep credentials out of the page and GitHub

1. Native **Swift** component owns the OAuth flow, provider requests, refresh and sign-out.
2. Put per-account refresh credentials in macOS **Keychain** (generic-password items, with stable service/account identifiers), via Security framework; never store access/refresh tokens in the SQLite workspace, localStorage, JavaScript, analytics or any repository file. Keep access tokens in Swift memory where practical.
3. WKWebView receives **only sanitised message summaries/data models**, via a narrow native message bridge. JavaScript requests read-only actions with an account ID; it must never see the credential or be allowed to supply arbitrary provider URLs. Only HTTPS provider endpoints on a fixed allowlist are contacted by Swift.
4. Validate scheme/host, handle malformed/HTML email safely, escape all untrusted text in the UI, block remote embedded images by default, bound attachment sizes and avoid caching message bodies in the first iteration.
5. Store provider/account ID and user-controlled display label locally (not GitHub). Explicit disconnect revokes a token if supported and deletes its Keychain item and locally cached message data.
6. **Important macOS packaging consideration:** Atlas currently uses local compilation and ad-hoc app signing. Test Keychain access across in-app app replacement and signing changes on a real Mac, because identity/entitlement mismatches can break token retrieval.
7. If the existing Python localhost service is retained for UI data, do not pass OAuth tokens to it or expose unauthenticated mailbox endpoints. Prefer Swift-owned mailbox API calls behind the existing local authenticated UI boundary.

Apple Keychain documentation: https://developer.apple.com/documentation/security/using-the-keychain-to-manage-user-secrets ; https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains

## 4. Small implementation sequence and acceptance tests

**A. Authentication proof of concept (roughly 2–5 engineering days):**
- Sign in with one Microsoft personal account using PKCE.
- Retrieve the latest ten message metadata records and render their sender/subject/received time.
- Verify token persistence, manual refresh, disconnect, and failed/expired credentials on the real Mac.
- Repeat on one Gmail test account after deciding between Personal and External audience.

**B. Unified read-only viewer (roughly 1–3 additional weeks depending on OAuth approvals):**
- Support multiple account IDs, provider-neutral message records, All / Work / Personal / Other tabs, refresh state and stable ordering.
- Include pagination and incremental updates, unread badges if scopes allow, duplicate handling and per-account error messages.
- No cross-provider password sharing or cloud-side relay.
- End-to-end tests for consent refusal, revoked/expired refresh tokens, sign-out, app restart, update preserving credentials, provider rate limiting, revoked mail permissions, and hostile HTML/body content.
- A full Gmail production verification process, if required, is **external and unpredictable** and is not included in the code estimate.

**C. Later enhancements:** Message body, local search, drafts/replies, calendar, and background notifications only after explicit permissions and extra testing.

## 5. Risks and decision gates

- **Biggest obstacle:** Google restricted Gmail scopes and production verification for multiple identities.
- **Microsoft work mail:** individual organisations can block this app without administrator approval.
- **Security:** handling tokens and HTML email in a native app with a WKWebView front end; keep the browser/UI isolated from credentials.
- **Packaging:** test Keychain continuity after Atlas's signed updater replaces the local binary.
- **Privacy:** mail previews may contain personal or sensitive data; store minimally, keep on-device, do not log message content, never commit real sample email.
- **Reliability:** per-account reconnection UI when tokens expire/revoke; avoid claiming the inbox is connected just because a shortcut opens an official site.

**Recommendation:** Build **Microsoft `Mail.ReadBasic` first** as the lower-friction prototype. In parallel choose the Google account strategy. Only promise a true unified inbox after two separate accounts have completed live read-only auth and restart/update tests.

## Official reference index

- Google installed-app OAuth: https://developers.google.com/identity/protocols/oauth2/native-app
- Gmail scopes: https://developers.google.com/workspace/gmail/api/auth/scopes
- Google audience/Personal mode: https://support.google.com/cloud/answer/15549945?hl=en
- Google restricted verification: https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification
- Microsoft native auth: https://learn.microsoft.com/en-us/entra/identity-platform/authentication-flows-app-scenarios
- Microsoft Graph scopes: https://learn.microsoft.com/en-us/graph/permissions-reference
- Microsoft tenant consent: https://learn.microsoft.com/en-us/entra/identity-platform/consent-types-developer
- Apple Keychain: https://developer.apple.com/documentation/security/using-the-keychain-to-manage-user-secrets

## Atlas 0.6 integration point (verified against v0.6.0)

- The current workspace data stores user-created account **labels and inbox web addresses**, not authorised email connections, under `data.settings.mail`. Each entry has `id`, `name` and `url`; the existing Home mail tabs and Mail page open those browser URLs.
- **Do not** reuse the `url` as an OAuth endpoint, access-token destination or provider identity proof. Any user-editable inbox URL is only a shortcut.
- Introduce a separate, explicitly authorised native account linkage keyed by locally generated stable account ID. Store provider type, display label and non-secret linkage metadata in the workspace if needed; Keychain credentials remain Swift-only. Existing `settings.mail` entries migrate as unconnected shortcuts, preserving labels and links.
- If linking a shortcut to a real mailbox, ask for explicit provider authorisation instead of silently turning it into an authenticated account. Avoid writing a refresh token, access token, message body or client secret to `settings.mail`.
- In the Swift/WKWebView bridge, expose an allowlisted read-only command such as `listMailSummaries(accountId, cursor)`; never expose credentials, raw HTTP fetch proxies or a freely chosen URL.
- This document covers future integration architecture only; version 0.6.0 contains **no** real Gmail or Outlook inbox integration.
