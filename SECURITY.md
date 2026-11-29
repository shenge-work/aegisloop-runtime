# Security policy

AegisLoop Runtime is currently a scaffold and is not production-hardened.

Do not publish secrets, private datasets, real user content or sensitive traces in GitHub issues. For a suspected vulnerability, use GitHub's private vulnerability reporting for this repository when available, or contact the maintainers through the repository profile without including exploit-sensitive data publicly.

Production deployments must replace the local identity adapter with verified OIDC/JWT, rotate all example credentials, restrict artifact and database access, and run the authorization and recovery suites before enabling real tools.
