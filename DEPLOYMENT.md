# Deploying AccessScan

This guide puts AccessScan on the internet. You don't need to have used any of these services
before. Everything happens in your web browser, and there is nothing to install.

AccessScan has three parts, and each one goes to a different service:

| Part | What it does | Where it goes |
| --- | --- | --- |
| Database | Stores the reports | [Neon](https://neon.com) |
| API | Downloads pages and checks them | [Google Cloud Run](https://cloud.google.com/run) |
| Website | What people see and click on | [Vercel](https://vercel.com) |

They are set up in that order because each one needs something from the one before: the API needs
the database's address, and the website needs the API's address.

**Steps:** [Before you start](#before-you-start) · [1. Database](#step-1-create-the-database-neon) ·
[2. API](#step-2-deploy-the-api-cloud-run) · [3. Website](#step-3-deploy-the-website-vercel) ·
[4. Connect them](#step-4-let-the-website-use-the-api) ·
[5. Check that it works](#step-5-check-that-it-works) ·
[Updating](#updating-it-later) · [Troubleshooting](#troubleshooting) ·
[Removing it](#removing-everything)

## Before you start

**You need:**

- A GitHub account with this project pushed to it. Open its **Actions** tab and check that the
  latest run has a green tick.
- A Google account, and a payment card. Google asks for one even if you stay within the free
  allowance.

**What it costs.** For a small personal site, usually nothing or a few cents a month:

| Service | Free allowance (checked December 2026) |
| --- | --- |
| Neon | 1 GB of storage and 100 "CU-hours" of compute time a month for each project |
| Cloud Run | 2 million requests and 50 hours of processing a month |
| Vercel | The Hobby plan is free |

Google also stores a copy of the API each time you deploy it. These add up slowly and can cost a
few cents.

**You will collect three values.** Keep a note open to paste them into:

| Value | Looks like | Secret? |
| --- | --- | --- |
| Database address | `postgresql://...neon.tech/neondb?...` | **Yes.** It contains a password. |
| API address | `https://accessscan-api-....run.app` | No |
| Website address | `https://....vercel.app` | No |

> **About the secret:** anyone who has the database address can read and delete everything in the
> database. Don't put it in a file in this project, a chat, or a screenshot. If it ever leaks,
> [change the password](#changing-the-database-password).

In the commands below, replace anything in `CAPITALS-LIKE-THIS` with your own value.

## Step 1: Create the database (Neon)

1. Go to <https://console.neon.tech> and sign up. Signing in with GitHub is easiest.
2. Click **New Project** and fill in:
   - **Project name:** `accessscan`
   - **Region:** **AWS US East 1 (N. Virginia)**. The API will run in the same area, which keeps it
     fast.
   - **Postgres version:** 17, if it asks. (It may be under **Services** > **Postgres database**.)
3. Click **Create project**.
4. Click **Connect** at the top of the page.
5. **Turn off the "Connection pooling" switch.** It starts switched on.
6. Copy the address and paste it into your notes as your **database address**.

It should start with `postgresql://`, and it should **not** contain `-pooler`. If it does, the
switch is still on.

> **Why turn pooling off?** The API sets up its own tables each time it starts, and Neon says to use
> a direct connection for that. Pooling helps when many servers share a database. This project has
> one.

## Step 2: Deploy the API (Cloud Run)

### 2.1 Create a Google Cloud project

1. Go to <https://console.cloud.google.com> and sign in. Accept the terms if it asks.
2. Click the project menu at the top left of the page, then **New project**. Name it `accessscan`
   and click **Create**.
3. Open the project menu again and select your new project. Note its **Project ID**, which is often
   the name with numbers added, such as `accessscan-471203`.
4. Go to <https://console.cloud.google.com/billing> and follow the steps to add a billing account
   with your card. If it asks, link it to your new project.

**Set up a spending alert.** Still in **Billing**, open **Budgets & alerts** and create a budget of
$5 a month. Google will email you as spending gets close to it. This is only a warning: it does
not stop the spending.

### 2.2 Open Cloud Shell

Cloud Shell is a command line that runs in your browser and already has everything you need.

1. Click the **Activate Cloud Shell** button at the top right of the page. Its icon is `>_`.
2. A black panel opens at the bottom. Click **Authorize** if it asks.

Copy each command below, paste it into that panel and press Enter. Wait for each to finish before
you start the next.

First, tell it which project to use:

```bash
gcloud config set project YOUR-PROJECT-ID
```

Then save some values that later commands use:

```bash
export PROJECT_ID=$(gcloud config get-value project)
export PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
export REGION=us-east4
echo "Project: $PROJECT_ID  Number: $PROJECT_NUMBER  Region: $REGION"
```

The last line should show all three. `us-east4` is Northern Virginia, next to your database.

> **If you close Cloud Shell and come back,** it forgets these values. Run both commands again.

### 2.3 Turn on the services

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com compute.googleapis.com
```

This can take a minute or two. Then give Google's build service permission to build the API:

```bash
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:$PROJECT_NUMBER-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder
```

### 2.4 Store the database address safely

The address goes into Secret Manager, which is Google's safe for passwords. Run this, paste your
database address, and press Enter. **Nothing appears when you paste. That is on purpose:**

```bash
read -rsp "Paste the database address, then press Enter: " DB_URL; echo
```

Check that it looks right, without showing it:

```bash
case "$DB_URL" in
  *-pooler.*) echo "STOP: pooling is still on. Go back to step 1." ;;
  postgresql://*) echo "Looks good." ;;
  *) echo "STOP: it should start with postgresql://. Copy it again." ;;
esac
```

If it says `Looks good.`, save it:

```bash
printf '%s' "$DB_URL" | gcloud secrets create accessscan-database-url --data-file=-
unset DB_URL
```

Otherwise, run the `read` command again with the right address.

### 2.5 Create an account for the API

The API gets its own Google account, which can do only one thing: read that secret. If someone ever
broke into the API, they couldn't touch anything else in your project.

```bash
gcloud iam service-accounts create accessscan-api --display-name="AccessScan API"
```

```bash
gcloud secrets add-iam-policy-binding accessscan-database-url \
  --member="serviceAccount:accessscan-api@$PROJECT_ID.iam.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor
```

If the second command says the account doesn't exist, wait a minute and run it again.

### 2.6 Deploy

Download the project's code into Cloud Shell:

```bash
git clone https://github.com/YOUR-GITHUB-NAME/AccessScan.git
cd AccessScan/backend
```

(If your repository is private, run `gh auth login` first and follow the steps.)

Deploy it:

```bash
gcloud run deploy accessscan-api \
  --source . \
  --region $REGION \
  --max 1 \
  --memory 1Gi \
  --concurrency 10 \
  --allow-unauthenticated \
  --service-account accessscan-api@$PROJECT_ID.iam.gserviceaccount.com \
  --set-secrets DATABASE_URL=accessscan-database-url:1 \
  --set-env-vars TRUSTED_PROXY_HOPS=1
```

If it offers to create a repository called `cloud-run-source-deploy`, type `y` and press Enter. The
first time takes several minutes. At the end it prints a **Service URL**. Copy it into your notes
as your **API address**.

**What the settings mean:**

| Setting | Why |
| --- | --- |
| `--max 1` | **Important.** Runs only one copy of the API. It counts each visitor's scans in its own memory, so with two copies, each would count separately and the limit would stop working. It also caps your bill. |
| `--memory 1Gi` | A large page took up to about 420 MB to check in testing. The default, 512 MB, isn't enough for two at once. |
| `--concurrency 10` | Handles up to 10 requests at a time, so memory doesn't run out. Others wait their turn. |
| `--allow-unauthenticated` | Lets anyone use the API without a Google login. |
| `--service-account` | Runs as the limited account from step 2.5. |
| `--set-secrets` | Gives the API the database address from Secret Manager. |
| `TRUSTED_PROXY_HOPS=1` | Cloud Run passes on each visitor's address. This tells the API how to read it, so people can't fake it to dodge the scan limit. |

### 2.7 Check the API

Save your API address, then ask the API if it is running:

```bash
export API=YOUR-API-ADDRESS
curl $API/health
```

You should see `{"status":"ok","version":"0.1.0"}`. Now check that it can reach the database:

```bash
curl $API/sites/example.com/history
```

You should see `{"detail":"No scans recorded for example.com."}`. That is a success: the API looked
in the database and found nothing, because nothing has been scanned yet.

Last, check that it is limited to one copy:

```bash
gcloud run services describe accessscan-api --region $REGION --format=yaml | grep -i maxscale
```

One line should end in `'1'`. If another line shows a bigger number, that's fine: the smallest one
wins.

## Step 3: Deploy the website (Vercel)

1. Go to <https://vercel.com/signup> and sign up with GitHub. Choose the free **Hobby** plan.
2. Go to <https://vercel.com/new>. Find **AccessScan** in the list and click **Import**. If it isn't
   there, follow the link to give Vercel access to the repository.
3. **Root Directory:** click **Edit**, choose the **`frontend`** folder, and confirm. Vercel should
   then show **Next.js** as the framework.
4. Open **Environment Variables** and add one:
   - **Key:** `NEXT_PUBLIC_API_BASE_URL`
   - **Value:** your API address, including the `https://`
5. Click **Deploy** and wait for it to finish.
6. Open the project's **Overview** page and copy the address under **Domains**. Paste it into your
   notes as your **website address**.

Make sure you copy the main address. Vercel also makes one with random letters in it for every
deployment, and the API won't accept those.

You can open the site now, but **scanning won't work yet**. The API doesn't know your website.

## Step 4: Let the website use the API

For safety, the API refuses requests from websites it doesn't know. Go back to Cloud Shell and tell
it about yours, with no `/` at the end:

```bash
gcloud run services update accessscan-api --region us-east4 \
  --update-env-vars FRONTEND_ORIGINS=https://YOUR-WEBSITE.vercel.app
```

AccessScan is now live.

## Step 5: Check that it works

**Try it.** Open your website, scan `example.com`, and check that:

- [ ] a report appears;
- [ ] the report is still there after you reload the page;
- [ ] **Score history** shows the scan.

**Check the browser's security policy.** On your website, press F12 and open the **Console** tab.
Reload the page. There should be no red messages that mention `Content Security Policy`.

**Check the scan limit.** In Cloud Shell, run this. It asks for 12 scans in a row and pretends to be
a different visitor each time:

```bash
export API=YOUR-API-ADDRESS
for i in $(seq 12); do
  curl -s -o /dev/null -w '%{http_code}\n' -X POST $API/scans \
    -H 'Content-Type: application/json' -H "X-Forwarded-For: 203.0.113.$i" \
    -d '{"url":"http://localhost/"}'
done
```

You should see `400` ten times, then `429` twice. The `400`s are the API refusing to scan a private
address, and the `429`s are the limit. Getting `429` means the disguise didn't work, which is what
you want.

**Then, within a minute,** scan a page on your website. It should work, because your computer is a
different visitor from Cloud Shell.

| What you see | What it means |
| --- | --- |
| Ten `400`s, two `429`s, and your scan works | All good. |
| Twelve `400`s | The disguise worked, so people can dodge the limit. `TRUSTED_PROXY_HOPS` is wrong. |
| Your own scan says "Too many scans" | Everyone shares one limit. `TRUSTED_PROXY_HOPS` is missing or is `0`. |

## Updating it later

**The website** updates itself. Each time you push to the `main` branch on GitHub, Vercel deploys
the new version.

**The API** doesn't. After you push a change to `backend/`, run this in Cloud Shell:

```bash
cd ~/AccessScan && git pull && cd backend
gcloud run deploy accessscan-api --source . --region us-east4
```

It keeps all your settings, and updates the database's tables by itself if they changed.

### If an update breaks something

- **Website:** in Vercel, open **Deployments**, find the last one that worked, open its **⋯** menu
  and choose **Instant Rollback**.
- **API:** in the Google Cloud console, open **Cloud Run** > **accessscan-api** > **Revisions**,
  then use **Manage traffic** to send 100% to the previous revision.

### Changing the database password

1. In Neon, open **Postgres database** > **Roles**, then choose **Reset password** from the role's
   menu.
2. Copy the new address, as in [step 1](#step-1-create-the-database-neon). Remember to turn pooling
   off.
3. In Cloud Shell, run the `read` and `case` commands from
   [step 2.4](#24-store-the-database-address-safely) again. Then save it as a new version:

   ```bash
   printf '%s' "$DB_URL" | gcloud secrets versions add accessscan-database-url --data-file=-
   unset DB_URL
   ```

4. It prints the new version's number. Use that number in place of `2`:

   ```bash
   gcloud run services update accessscan-api --region us-east4 \
     --update-secrets DATABASE_URL=accessscan-database-url:2
   ```

Scans and reports won't work between the first and last of these steps.

### Using your own domain name

1. In Vercel, open **Settings** > **Domains** and follow the steps to add it.
2. Repeat [step 4](#step-4-let-the-website-use-the-api) with the new address. To allow both the old
   and the new one, write it like this:

   ```bash
   gcloud run services update accessscan-api --region us-east4 \
     --update-env-vars '^;^FRONTEND_ORIGINS=https://YOUR-DOMAIN,https://YOUR-WEBSITE.vercel.app'
   ```

   The odd `^;^` at the start tells Google that the comma is part of the value.

If you ever put a Google load balancer in front of the API, set `TRUSTED_PROXY_HOPS` to `2`.

## Troubleshooting

**To see the API's error messages,** run this in Cloud Shell:

```bash
gcloud run services logs read accessscan-api --region us-east4 --limit 50
```

### While deploying the API

| Problem | What to do |
| --- | --- |
| `PERMISSION_DENIED`, or the build fails straight away | New permissions take a few minutes to work. Wait, then deploy again. If it still fails, repeat step 2.3. |
| "The user-provided container failed to start and listen on the port" | Almost always the database. Look at the error messages. `password authentication failed` or `could not translate host name` means the address is wrong: [save it again](#changing-the-database-password). |
| "Permission denied on secret" | Repeat the second command in step 2.5, then deploy again. |
| A command says `--region` or `--member` is wrong or empty | Cloud Shell forgot the saved values. Repeat step 2.2. |
| Opening the API address shows **403 Forbidden** | Run `gcloud run services update accessscan-api --region us-east4 --no-invoker-iam-check` |

### On the website

| Problem | What to do |
| --- | --- |
| "Could not reach the AccessScan service" | Usually step 4. Check that the address matches your website exactly: `https`, not `http`, and no `/` at the end. If that's right, check that the API address in Vercel is right too. |
| The Vercel build fails with "NEXT_PUBLIC_API_BASE_URL must be a full URL" | The value is missing its `https://`. Fix it under **Settings** > **Environment Variables**, then redeploy. |
| You changed a value in Vercel and nothing happened | The website only reads it when it is built. Open **Deployments**, then the **⋯** menu on the latest one, and choose **Redeploy**. |
| Vercel says it can't find Next.js | The Root Directory isn't `frontend`. Fix it under **Settings** > **Build and Deployment**. |
| The build works on GitHub but fails on Vercel | Vercel may be using a newer Node.js. In `frontend/package.json`, change `">=24"` to `"24.x"`, which is the version GitHub tests with. |
| A preview of a branch can't scan anything | That's expected. Previews have their own addresses, which the API doesn't know. |
| The page appears but buttons do nothing | Look in the browser's console (F12). If it mentions `Content Security Policy`, the scripts are being blocked. Roll back to the last version that worked. |

### Slow or failing scans

| Problem | What to do |
| --- | --- |
| The first scan after a while is slow | That's normal. The API and the database go to sleep when nobody is using them, and take a few seconds to wake up. |
| "Too many scans" | The limit is 10 a minute for each visitor. To change it, run the command in step 4 with `SCAN_RATE_LIMIT=20` instead of `FRONTEND_ORIGINS=...`. |
| Scans fail at the end of the month | You may have used up Neon's free hours. They reset each month, and Neon's dashboard shows how many are left. |

## Removing everything

1. **Google Cloud:** go to <https://console.cloud.google.com/cloud-resource-manager>, select your
   project and click **Delete**. This removes the API and the secret, and stops all charges.
2. **Vercel:** open the project's **Settings**, scroll to the bottom and click **Delete Project**.
3. **Neon:** open the project's **Settings** and delete the project. **This erases every report.**
