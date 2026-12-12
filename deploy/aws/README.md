# Temporary AWS demo

The existing Docker image serves the React frontend and FastAPI backend. A single
EC2 host in Hyderabad also runs Evolution API 2.3.8, its PostgreSQL database and
Redis. Caddy supplies HTTPS on a stable AWS Elastic IP using an automatically
renewed Let's Encrypt short-lived IP certificate. Only ports 80 and 443 are public.
Port 80 redirects to HTTPS and supports certificate validation. Evolution,
PostgreSQL and Redis publish no host ports; the app is bound to host loopback.
CloudFront was unavailable because this AWS account requires verification.

This is a short-lived, single-server demo. App releases briefly restart the app;
it is not a highly available deployment. Existing Neon data and authentication
stay in their current region. AI provider limits and network latency still apply.

## Provisioning

1. Store the app's existing configuration in SSM Parameter Store as a SecureString
   named `/cheppu/demo/app-env`. Use unquoted `KEY=value` lines, with no multiline
   values. Never commit this file, print its contents, or pass keys as shell arguments.
   Include `DATABASE_URL`, provider keys, `NEON_AUTH_URL` and the admin allowlist.
2. Validate `stack.yaml`, then create the stack in `ap-south-2` with `CAPABILITY_IAM`.
   Supply an explicit future `StopAt` in IST (`YYYY-MM-DDTHH:MM:SS`) and the exact
   GitHub OIDC subject for `main`. Newer repositories include immutable owner and
   repository IDs in this subject. Check the repository's actual OIDC settings.
   The template creates a GitHub OIDC provider; reuse an existing provider instead
   if the account already has one.
3. Wait for CloudFormation and the SSM managed instance to become ready.
   Inspect cloud-init through SSM if Docker or
   Compose is not ready. Do not replace the instance to repair a bootstrap failure.
4. Add these GitHub repository variables from the stack outputs:

   | Variable | Stack output |
   | --- | --- |
   | `AWS_DEMO_ROLE_ARN` | `GitHubRoleArn` |
   | `AWS_DEMO_REPOSITORY_URI` | `RepositoryUri` |
   | `AWS_DEMO_INSTANCE_ID` | `InstanceId` |
   | `AWS_DEMO_DEPLOY_DOCUMENT` | `DeployDocumentName` |
   | `AWS_DEMO_URL` | `AppUrl` |

5. Merge the deployment workflow into `main` and run **AWS demo**. It builds once,
   tests without a network, then deploys that exact image digest through SSM.
   The deployment role cannot read application secrets or send arbitrary commands.
6. Add the exact `AppUrl` to Neon Auth's trusted origins. Confirm admin sign-in in
   a browser, then open the WhatsApp connection page and scan its QR code using
   WhatsApp > Linked devices. Linking the user's phone requires the user.
7. Test one text exchange, one voice note and one PDF delivery with the linked
   phone before the demo. These actions send messages and require an agreed test
   recipient. The automated smoke test sends no messages.

## Deployment and rollback

Each deploy reads the current SecureString onto the encrypted server disk with
owner-only permissions. Generated Evolution, webhook and PostgreSQL credentials
remain on that disk across releases. Docker volumes hold pairing state, PDFs and
the Evolution database. Never run `docker compose down -v`.

Container health failures restore the previous app image, Compose file, Caddyfile
and app configuration. This does not reverse database migrations. The Evolution version
is pinned; upgrading it requires a separate database backup and migration review.
To roll back manually, invoke the stack's SSM deployment document with a previously
tested `ImageDigest`. ECR keeps the five latest releases.

## Stop, restart and costs

The required EventBridge schedule stops this instance at `StopAt`; it does not
delete data. No CI job automatically starts a stopped instance. To reuse it:

```powershell
aws ec2 start-instances --instance-ids <InstanceId> --region ap-south-2 --profile cheppu
```

Update the scheduled stop time before the next session. To stop early, use
`stop-instances` with the same arguments. Docker restarts the services on boot.
The Elastic IP and HTTPS URL remain stable across stop/start. Caddy renews the
IP certificate automatically while running; after a long stop, allow certificate
renewal to complete before using the app.

As checked on 2026-12-12, a Hyderabad Linux `m7i-flex.large` costs $0.10075/hour
($2.42/day) for compute alone and is eligible for this account's Free Plan. Add encrypted gp3 storage, Elastic IP,
ECR storage, data transfer, taxes and external provider costs. The flexible
instance family suits intermittent demo traffic; sustained heavy load needs reassessment.
Storage, image and Elastic IP charges continue when the server stops. A budget alert is not
a hard spending cap.

After final use, export required data before deleting the stack. The root EBS
volume and ECR repository are deliberately retained; remove them separately only
after confirming backups are no longer needed. Delete the SecureString separately
when it is no longer needed. Do not delete the existing Neon database or auth setup.
