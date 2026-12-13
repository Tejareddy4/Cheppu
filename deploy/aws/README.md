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

## LiveKit citizen voice

The `/kiosk` guided voice conversation uses LiveKit Cloud for WebRTC audio when
the `voice-agent` is registered and healthy. Gemini Live remains the speech model;
it uses a 1.1-second silence window and allows speech to interrupt a reply. Tune
`LIVEKIT_VOICE_SILENCE_MS` (500–3000) in the existing SSM configuration for shorter
or longer pauses. This is provider VAD, not LiveKit's semantic turn detector.
Pause/resume and the document-verification microphone hold use the same room.
The existing application and RAG endpoints still handle every form/tool operation.

Deployment enables the `livekit` Compose profile only when `LIVEKIT_URL`,
`LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, and `GEMINI_API_KEY` are all present in
the existing SecureString. It runs the worker from the same tested image as the
app, checks worker registration, and opens no new inbound ports. A failed worker
health check rolls back the release. The app falls back to direct Gemini Live
(then the existing HTTP voice flow) if the worker is unavailable at connection time.
Mid-call loss falls back to HTTP voice without retrying the last form write.

`GET /api/session/livekit/status` reports configuration and worker registration;
it does not prove microphone quality or model availability. Browser tokens expire
after five minutes, grant only one room and microphone publication, and dispatch
only the citizen worker. Calls end when the browser leaves or after 30 minutes.
No audio recording is requested. LiveKit Cloud and Gemini usage have their own
billing; the AWS budget is not a cap on those providers. The EC2 stop schedule
also stops this worker.

For local development, use a separate LiveKit project or set a unique
`LIVEKIT_VOICE_AGENT` in both app and worker. Set `LIVEKIT_VOICE_ENABLED=true`, then
run `docker compose --profile livekit up -d --build app voice-agent`. Keep existing
credentials in the ignored `.env` file. The optional desk avatar worker remains
separate; this worker serves citizen application voice, not telephone SIP calls.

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

### Custom domain

Point the hostname's A record to the stack's Elastic IP and remove conflicting
ALIAS/CNAME/AAAA records for that hostname. Set the stack's `CustomDomain`
parameter to the hostname only (for example, `cheppu.tejareddy.fun`), preserving
all other parameters. Review the change set: only the deployment document and
public URL output should change; the instance and persistent volumes stay intact.
An empty `CustomDomain` keeps the original IP-based URL.

Add the new HTTPS origin to the existing Neon Auth branch's trusted domains and
set the GitHub repository variable `AWS_DEMO_URL` to the updated `AppUrl` output.
Invoke the deployment document with the currently deployed image digest, or run
the normal GitHub deployment. Caddy obtains and renews the hostname certificate;
the same public URL is passed to the app for callbacks. No new AWS resource is
needed. The configured domain becomes the app's public address; the IP-only URL
is no longer the configured site. Verify HTTPS, admin auth redirects, and voice
on the new origin. Existing browser sessions may require signing in again.

### Release updates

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
