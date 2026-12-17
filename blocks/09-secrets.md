## Block 9. Passwords

> Say first: Step 11 of 14, about 2 minutes (about 10 minutes left in setup).

- Which password manager do you use, if any?

If none, recommend one that works on their device and offer to help set it up at their level. Rule: when an account is created, its password is generated and saved to the password manager in the same step. It is never shown in chat or written to any file. Only its name goes in the tracker.

Saves to: `me/answers.yaml` secrets.password_manager (bitwarden, 1password, keychain, secret-tool or command) and vault. Its command-line tool must be installed and signed in (Bitwarden unlocked with BW_SESSION; 1Password with `op signin`). `python3 -m callback fill accounts` shows what Callback can reach.
