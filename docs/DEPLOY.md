# First deploy to AWS, step by step

For someone who has never used AWS, on a Mac. Run every command in the same Terminal window, from the folder of this repository. Commands that show `<...>` need a value from you.

You need an AWS account (sign up at https://aws.amazon.com), plus Python 3.12 and Node.js on this computer. Everything runs in the Sydney Region, `ap-southeast-2`, the only one this AWS account allows. `REGION=<region> make deploy` picks another one.

## 1. Get ready (once)

| Command | What it does | Success looks like |
|---|---|---|
| `brew install awscli` | Installs the AWS command line tool. Without Homebrew, use the installer from https://aws.amazon.com/cli/. | It ends without an error. |
| `aws --version` | Shows the version. | `aws-cli/2.32.0` or higher. Older versions have no `aws login`. |
| `make setup` | Installs the Python packages this project uses. | It ends with "Successfully installed …", or says they are already there. |
| `bash scripts/gate.sh` | Runs all checks on this computer. It does not touch AWS. | The last line is `GATE GREEN`. |

## 2. Sign in

| Command | What it does | Success looks like |
|---|---|---|
| `aws configure set region ap-southeast-2 --profile signin` | Remembers Sydney as the Region for signing in. | It prints nothing. |
| `aws login --profile signin` | Opens the browser, where you sign in to AWS as usual. No password or key is stored in this project. | The browser says you are signed in, and Terminal confirms it. |
| `aws configure set region ap-southeast-2 --profile blanketrun` | Starts a second profile, the one the deploy tools use. | It prints nothing. |
| `aws configure set credential_process "aws configure export-credentials --profile signin --format process" --profile blanketrun` | Lets that profile borrow your sign-in, also in tools that do not know `aws login`. | It prints nothing. |
| `export AWS_PROFILE=blanketrun` | Uses that profile in this Terminal window. **Repeat it in every new window.** | It prints nothing. |
| `aws sts get-caller-identity --query Account --output text` | Asks AWS who you are. | Your 12-digit account number. You need it in the next step. |

## 3. Give the app its AI key (once)

Groq runs the AI model that words the reroute messages. Create a free API key at https://console.groq.com/keys. The key goes straight into AWS: never put it in a file of this repository, and never print it.

| Command | What it does | Success looks like |
|---|---|---|
| `read -rs GROQ_API_KEY` | Waits for the key. Paste it and press Return. | It shows nothing, not even while you paste. |
| `aws ssm put-parameter --name /blanketrun/groq_api_key --type SecureString --value "$GROQ_API_KEY" --region ap-southeast-2` | Stores the key encrypted in your AWS account. Add `--overwrite` to replace an older key. | A few lines with `"Version": 1`. |
| `unset GROQ_API_KEY` | Makes this Terminal window forget the key. | It prints nothing. |
| `make llm-smoke LLM_PROVIDER=groq` | Asks the model one test question, as the app would. | A choice, a message in Hinglish, and a latency below 10 seconds. |

**If the last command says that the model does not exist or that you have no access to it:** on 19 December 2026, Groq listed the default, `llama-3.3-70b-versatile`, for enterprise customers only. Its replacement is `openai/gpt-oss-120b`. Try `make llm-smoke LLM_PROVIDER=groq LLM_MODEL=openai/gpt-oss-120b`. If that works, run `export LLM_MODEL=openai/gpt-oss-120b` before every `make deploy`. The app's label would still say "Llama on Groq".

Without a working key or model, the app still works and uses standard messages.

## 4. Deploy the backend

Replace the example address with the one that should get the coordinator's alerts.

| Command | What it does | Success looks like |
|---|---|---|
| `npx --yes aws-cdk@2 bootstrap aws://<account-number>/ap-southeast-2` | Prepares your account for deployments. Needed once per account. | `Environment aws://…/ap-southeast-2 bootstrapped`. |
| `export ALERT_EMAIL=coordinator@example.org` | Remembers the address for every `make deploy` in this window. | It prints nothing. |
| `make deploy` | Packages the code and creates everything in AWS. This takes several minutes. | It ends with "Deployed." and three lines: `ApiUrl`, `EventsUrl` and `EventsKey`. |

Then open the email from "AWS Notifications" and click **Confirm subscription**. Until then, no alert is delivered. Look in the spam folder too.

Check that the backend answers:

| Command | What it does | Success looks like |
|---|---|---|
| `curl -X POST <ApiUrl>/sessions` | Creates a demo board. | `{"sid":"…"}` with eight letters and digits. |
| `make invariants SID=<sid>` | Checks that board's numbers in the database. | Every line starts with `PASS`. |

## 5. Put the web app online

| Command | What it does | Success looks like |
|---|---|---|
| `make web-zip` | Writes the three values into `web/.env.production`, builds the web app and packs it. | `Ready to upload: build/web.zip`. |
| `open build` | Opens the folder with the file in Finder. | You see `web.zip`. |

Now in the browser:

1. Open https://ap-southeast-2.console.aws.amazon.com/amplify/ and choose to create (or deploy) an app.
2. Choose **Deploy without Git**, then **Next**.
3. Name the app `blanket-run` and the branch `staging`. Choose drag and drop.
4. Drop `web.zip` on the page and choose **Save and deploy**.
5. When it is done, copy the address. It looks like `https://staging.<id>.amplifyapp.com`.

The page opens, but it says that Blanket Run can't be reached. That is expected: the API does not know this address yet.

| Command | What it does | Success looks like |
|---|---|---|
| `export WEB_ORIGIN=https://staging.<id>.amplifyapp.com` | Remembers the address for every `make deploy` in this window. | It prints nothing. |
| `make deploy` | Lets the web app at that address call the API. | "Deployed." with the same three lines as before. |

Reload the page. The board opens.

## 6. Check that it all works

- The badge in the header says **Live**, not "Polling".
- The banner shows tonight's temperature. The first forecast can take up to half an hour after the first deploy. An alarm email about a missing forecast may arrive in that time.
- In the judge console, "Run the storm" passes all its checks.
- "Play the whole story" reaches the end. It takes about two minutes.
- Maya's question says "Written by AI (Llama on Groq)", or "Written by Nova AI" with Bedrock. "Standard message" means that the AI did not answer. Everything else works anyway.

## Deploying again

**Set both values every time.** In a new Terminal window, repeat the three `export` lines (`AWS_PROFILE`, `ALERT_EMAIL`, `WEB_ORIGIN`) before `make deploy`. A deploy without `WEB_ORIGIN` locks the web app out, and one without `ALERT_EMAIL` stops the alerts.

If the web app changed, run `make web-zip` again and upload the new file to the same app in Amplify.

| Setting | Meaning | If you leave it out |
|---|---|---|
| `WEB_ORIGIN` | Address of the deployed web app | Only `http://localhost:5173` may call the API |
| `ALERT_EMAIL` | Who gets the coordinator's alerts | Nobody gets them |
| `REGION` | AWS Region of the stack. Use the same one for bootstrap and in the commands above | `ap-southeast-2` |
| `LLM_PROVIDER` | Who words the reroute messages: `groq`, `bedrock` (Amazon Nova Lite) or `none` | `groq` |
| `LLM_MODEL` | The model on Groq. Ignored with `bedrock` | `llama-3.3-70b-versatile` |
| `AI_AVAILABLE` | `false` deploys without AI. Standard messages are used | `true` |

### Switch to Amazon Bedrock

Bedrock refuses Nova Lite on this account for now, and a support case is open. Once AWS has solved it:

| Command | What it does | Success looks like |
|---|---|---|
| `make llm-smoke LLM_PROVIDER=bedrock` | Asks Nova Lite one test question. | A choice, a message and a latency. `Operation not allowed` means that Bedrock is still blocked. |
| `LLM_PROVIDER=bedrock make deploy` | Deploys again, with Nova Lite instead of Groq. Set `ALERT_EMAIL` and `WEB_ORIGIN` as for every deploy. | "Deployed." New reroute questions say "Written by Nova AI". |

To stay on Bedrock, run `export LLM_PROVIDER=bedrock` before later deploys. Without it, a deploy goes back to Groq.

### Switch AI off

To switch AI off at once, without a deploy (it takes up to a minute):
`aws ssm put-parameter --name /blanketrun/ai_enabled --value false --type String --overwrite --region ap-southeast-2`.
Use `--value true` to switch it on again. A deploy never changes this switch.

## If something goes wrong

| What you see | What to do |
|---|---|
| `Unable to resolve AWS account`, `ExpiredToken` or `Could not load credentials` | `export AWS_PROFILE=blanketrun`, then `aws login --profile signin`. Try again. |
| `This stack uses assets, so the toolkit stack must be deployed` | The bootstrap command from step 4 has not run for this account and Region. |
| `make deploy` ends with `ROLLBACK_COMPLETE` | Open https://ap-southeast-2.console.aws.amazon.com/cloudformation/, choose `BlanketRunStack`, then **Events**. The oldest red line has the reason. Fix it and run `make deploy` again. If that refuses to start, delete the stack there first. |
| Reroute questions say "Standard message" | Run `make llm-smoke` with the provider you deployed; it prints the reason. If you stored the Groq key after the deploy, the next question uses it. If you replaced a key, the old one can stay in use until the next `make deploy` that changes something, or until AWS restarts the function. |
| The web app can't reach Blanket Run | Compare `WEB_ORIGIN` with the address bar, then run `make deploy` again. |
| `AccessDenied` at the web address | The zip was packed by hand. Use `make web-zip`, which puts the files at the top of the zip. |

## Taking it all down

`cd infra && PATH="$PWD/../.venv/bin:$PATH" npx --yes aws-cdk@2 destroy` deletes the backend **and all its data**. Delete the web app in the Amplify console, under App settings.
