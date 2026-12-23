# Role and permission matrix

Default grants. The database is authoritative and editable through `PUT /api/v1/auth/roles/{role_id}/permissions`.

| Permission | system administrator | examination administrator | examination officer | examination centre operator | security auditor | investigator |
|---|---|---|---|---|---|---|
| `users.view` | yes | yes |  |  | yes |  |
| `users.manage` | yes |  |  |  |  |  |
| `roles.manage` | yes |  |  |  |  |  |
| `centres.view` | yes | yes | yes |  | yes |  |
| `centres.manage` | yes | yes |  |  |  |  |
| `exams.view` |  | yes | yes |  | yes | yes |
| `exams.manage` |  | yes |  |  |  |  |
| `question_banks.view` |  | yes | yes |  |  |  |
| `question_banks.manage` |  | yes | yes |  |  |  |
| `papers.generate` |  |  | yes |  |  |  |
| `papers.approve` |  | yes |  |  |  |  |
| `papers.release` |  | yes |  |  |  |  |
| `papers.view` |  | yes | yes |  |  | yes |
| `papers.receive` |  |  |  | yes |  |  |
| `papers.verify` |  |  |  |  |  | yes |
| `distributions.view` |  | yes | yes | yes | yes | yes |
| `security_events.view` | yes |  |  |  | yes | yes |
| `security_events.manage` | yes |  |  |  |  | yes |
| `leaks.investigate` |  |  |  |  |  | yes |
| `audit.view` | yes |  |  |  | yes | yes |

`papers.receive`, `papers.verify` and `leaks.investigate` are for other modules' routes; no route here uses them.

## Backend routes

| Records | Read | Create, update, delete |
|---|---|---|
| role | `roles.manage` | `roles.manage` |
| user | `users.view` | `users.manage` |
| examination centre | `centres.view` | `centres.manage` |
| exam | `exams.view` | `exams.manage` |
| question bank | `question_banks.view` | `question_banks.manage` |
| question | `question_banks.view` | `question_banks.manage` |
| generated paper | `papers.view` | `papers.generate` |
| paper distribution | `distributions.view` | `papers.release` |
| security event | `security_events.view` | `security_events.manage` |
| audit log | `audit.view` | not offered |

## Extra rules

- Paper updates, and creating a paper with a status other than `pending` or `generating`, need `papers.approve`.
- `created_by_user_id`, `generated_by_user_id`, `distributed_by_user_id` must be the caller's own, if sent.
- Centre operators can list distributions only with `?centre_id=<their centre>` and read only their own.
- Built-in roles cannot be renamed, deactivated or deleted. Nobody can change their own user record or role grants.
- Only a system administrator can assign that role or manage its holders.
- Non system administrators can grant only permissions they hold.
- `POST /api/v1/demo/publish` needs `roles.manage`.
