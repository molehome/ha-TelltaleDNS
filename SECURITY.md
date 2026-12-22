# Security

Fixes go into the newest release: please check that you're on it.

Please report vulnerabilities privately through GitHub's **Report a vulnerability** button on the Security tab of this repository, not in a public issue.

This integration connects only to the TelltaleDNS addresses you enter. It never follows redirects, so the API token can't be carried to another address, and it never reads the query log. Any other network call, any way to get at the token, and any change made without **Let Home Assistant make changes** turned on is treated as a security issue.

Which token permissions the integration needs, and how to replace or revoke a token, is in the [README](README.md#the-api-token).

Report problems in TelltaleDNS itself to [its own project](https://github.com/paimonsoror/telltaledns/security).
