# Kid Agent

Read `README.md`, `docs/security.md`, and the affected tests before changes. Keep
GTK, Pi roles, evidence broker, game ownership, player, and maintenance separate.
Never grant child sessions shell, network/fetch tools, install, desktop control,
automatic publishing, or the parent's Pi configuration. Don't remove player
isolation to fix compatibility. Offline Play must not need a Pi credential.

Provision managed Python 3.13 through `../UvEnvironments/project-env`; use an
explicit disposable checkout/environment pair for test dependency changes. Tests
must use temporary HOME/XDG data, fixtures not real accounts, and the existing
local desktop bus for portal-capable GUI tests. Never push without authorization.
