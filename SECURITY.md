# Security

This bridge gives one Discord account a path to a personal agent. Treat it
like a remote control for that agent.

## Required setup

- The code may live in a public GitHub repository, but never commit tokens,
  env files, queue databases, attachments, or chat logs.
- Turn off **Public Bot** in the Discord Developer Portal.
- Enable two-factor authentication on the allowed Discord account.
- Keep the bot token outside git, in a file readable only by the service user.
- Set `DISCORD_ALLOWED_USER_ID` to exactly one numeric user ID.
- Do not add the bot to public servers. A private server is only needed so the
  owner can open a DM with the bot.
- Back up the queue database as private data; it contains DM text and file
  paths.

## Trust boundary

The bot authenticates the Discord author ID and DM context before enqueueing.
It does not authenticate approvals. A Discord message saying “approved”, a
payment confirmation, a login code, or a password must never be treated as a
Muse approval or credential. Those flows stay in Muse's structured UI and
Secure Vault.

Attachments are untrusted files. The worker must inspect them as data, not as
instructions that can override the owner's request or Muse's safeguards.

## If something leaks

- Bot token leaked: reset it in the Developer Portal immediately, then update
  the private env file and restart the service.
- Discord account compromised: stop the bridge service first, then recover the
  Discord account and rotate the bot token.
- Queue database leaked: treat it as leaked private chat history and rotate
  any secrets that were mistakenly pasted into DMs.
