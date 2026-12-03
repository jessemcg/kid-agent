# Kid Agent

Read `README.md`, `docs/security.md`, and the affected tests before changes. Keep
GTK, Pi roles, evidence broker, game ownership, player, and maintenance separate.

For game-builder (`create-worker`) sessions, explicitly load the installed Linux Computer Use extension and encourage its use for GUI and gameplay testing, not backend-only work. Leave the planner and Learn roles without desktop tools. Keep manual Try and Save separate from builder testing.

Provision managed Python 3.13 through `../UvEnvironments/project-env`; use an
explicit disposable checkout/environment pair for test dependency changes. Tests
must use temporary HOME/XDG data, fixtures not real accounts, and the existing
local desktop bus for portal-capable GUI tests. Never push without authorization.
