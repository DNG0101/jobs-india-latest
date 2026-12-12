# Security and publication

Use authorized public sources. Store any required credential in the Actions secret SOURCE_TOKEN and check the configured HTTPS endpoint before changing it. Redirects are refused. Only repository maintainers should control source configuration, deployment workflows and public field mappings.

All repository files and retained source responses should be suitable for public disclosure. Mapping a new field makes its value eligible for publication. The browser renders text through DOM text nodes and limits clickable record URLs to HTTP(S). Tests run without source credentials; the pull-request workflow has read-only repository access. Only publishing runs need deployment and checkpoint write permissions.

## Browser access

The login is a display gate on a public site. Anyone can read the underlying public JSON, state branch and repository history. Confidential listings require a different storage and access design.

On unlock and reload the browser checks the owner's numeric GitHub ID and login using GET /user. Only the GitHub API receives the bearer header. The app uses AES-GCM with a random IV, encrypted localStorage data and a non-exportable IndexedDB key. No plaintext fallback is saved. Sign out clears the saved data. Token expiry, revocation or browser storage deletion requires entering a new token.

All projects on dng0101.github.io share an origin. Scripts running there can potentially use the key and token. Encryption does not protect against malicious same-origin scripts, compromised dependencies or someone using an unlocked browser. Use only on a trusted personal device and origin. Limit the token to this repository, with Actions write only for dispatch. This permission also allows other Actions operations. Revoke tokens in GitHub settings if exposure is suspected.
