# Publishing

Publishing sends a finished clip to **YouTube**, **X**, **TikTok** or **Instagram Reels** from inside Clip Factory. It is the only flow that leaves the machine (apart from URL import, model downloads and analytics sync), and it needs a developer app of your own. There is no hosted OAuth relay in the middle.

YouTube has native scheduled publishing. X, TikTok and Instagram use the same durable local queue and stay queued until the upload time. TikTok also has an **inbox** path for apps that have not passed TikTok's audit: the file is handed to the user's TikTok inbox and finished there.

## What you need

1. A rendered clip — publishing uploads the finished MP4, never the source. Render it on the **Render** step first.
2. A developer app for the platform you want. Publishing ships no client credentials.
3. A platform account that can publish: a YouTube channel, an X account, a TikTok account, or an Instagram **professional** account.
4. An operating-system credential store. Tokens go to Windows Credential Manager, macOS Keychain or Secret Service through `keyring`. If the store is unavailable, the Accounts tab says so and connecting stays off rather than writing tokens to disk.

## YouTube

In Google Cloud, create an OAuth client of type **Web application** and add the redirect URI the app shows under **Publish → Accounts**. It follows the origin that serves the page; the desktop shell and `scripts\run.cmd` use:

```text
http://127.0.0.1:8756/api/connections/callback
```

The desktop shell keeps port 8756 so that registration stays valid between launches. Set `CLIP_FACTORY_PORT` to start it elsewhere, then register the URI the Accounts tab shows for that port.

Enable **YouTube Data API v3** and **YouTube Analytics API** on the project. The app asks for `youtube.upload`, `youtube.readonly` and `yt-analytics.readonly`.

## X

In the X developer portal, create an OAuth 2.0 **confidential** client and add the same callback URI shown in the Accounts tab:

```text
http://127.0.0.1:8756/api/connections/callback
```

The app asks for `tweet.read`, `tweet.write`, `users.read`, `media.write` and `offline.access`. App permissions and the account's plan must allow posting and reading public metrics. X bills per API use; check the current plan before uploading a batch.

## TikTok

In the TikTok developer portal, add **Login Kit** and **Content Posting API** to your app, then register the callback shown in the Accounts tab:

```text
http://127.0.0.1:8756/api/connections/callback
```

The app asks for `user.info.basic`, `user.info.stats`, `video.upload`, `video.publish` and `video.list`. **Direct Post** with a public audience needs an app that has passed TikTok's audit. An unaudited app can still publish privately or use **Send to TikTok inbox**, which uploads the file and lets the creator finish the post in TikTok. The queue records an inbox hand-off as `done · inbox` and does not create a local post row because no post exists yet.

## Instagram Reels

Use the **Instagram API with Instagram Login** in a Meta app; a Facebook Page token is not used. The Instagram account must be a professional account, and the app needs the Instagram Business permissions `instagram_business_basic`, `instagram_business_content_publish` and `instagram_business_manage_insights`. Register the same callback URI:

```text
http://127.0.0.1:8756/api/connections/callback
```

Meta app review is required before accounts outside the app's testers can publish. The adapter uploads local renders through Instagram's resumable endpoint, so a public video URL is optional. Instagram's login token is exchanged for a 60-day token on connect and refreshed a week before it expires. Reels are public only in this app.

## Connecting

The **Publish** step in the guided flow lists connected accounts and the recent upload queue under the upload panel; **Manage accounts** jumps to the full workspace. Open **Publish → Accounts** there, choose a destination, paste the client ID and secret (TikTok calls the ID a **client key**; Instagram calls it an **app ID**), and press **Connect**. The tab shows the callback URL with a copy button: it follows the origin serving the page, so a backend running on another port needs that URL registered with the provider as well. The consent page opens in a browser tab. Approving it lands on the loopback callback, stores the account and shows a confirmation page. Return to Clip Factory; the Accounts tab refreshes when the window regains focus.

The client secret and token bundle are stored in the credential store, not in SQLite or the config file. A code expires after ten minutes. **Disconnect** revokes the token where the provider supports revocation and removes the local account. TikTok and Instagram tokens refresh through their own token endpoints; Instagram's 60-day token is refreshed proactively rather than after it stops working.

## The draft

| Field | Notes |
|---|---|
| **Title** | YouTube only. Prefilled from the clip's title, then the hook. Capped at 100 characters. |
| **Caption / description** | Prefilled from the hook. YouTube allows 5000 characters; TikTok and Instagram Reels allow 2200; X allows 280 after hashtags. |
| **Hashtags** | Space- or comma-separated, `#` optional. YouTube keeps 15, TikTok 20, Instagram 30, X 10. |
| **Visibility** | YouTube: private, unlisted or public. TikTok: public, friends or private. Instagram: public. X: public. YouTube and TikTok default to private on purpose. |
| **Audience** | YouTube requires a made-for-kids declaration on every upload; the toggle is that declaration. |
| **TikTok upload** | **Direct post** publishes immediately (audited app for a public audience). **Send to TikTok inbox** hands the file to the creator, who finishes it in TikTok. |
| **Schedule** | Optional date and time. YouTube holds the private upload and publishes it natively; X, TikTok and Instagram stay queued locally until that time. Hidden for an inbox hand-off. |

**Check against … limits** (the button names the platform) validates the draft against the same rules the upload enforces — duration, size, aspect, caption and title length, hashtag count. It never uploads. **Queue upload** does, or **Schedule for …** when a time is set.

Scheduling behaves differently by platform because the platforms do. YouTube accepts `publishAt` on a private video, so the upload happens now and YouTube releases it at the chosen time. X, TikTok and Instagram have no native scheduling in this app, so the job stays in the local queue with `scheduled_at` set and uploads when the time arrives — which means the app must be running then. A time in the past is rejected rather than treated as "now".

The app caps each draft to stay in short-form territory: YouTube Shorts three minutes and vertical or square, TikTok ten minutes, Instagram Reels three minutes, X 140 seconds. The server, not the browser, is the authority; the UI shows the returned issues.

Instagram publishes only to Reels. TikTok's inbox path hides caption, hashtags, visibility and schedule because TikTok asks for them after the upload.

## The queue

Uploads are durable jobs in SQLite, so closing the panel does not cancel one. Recent uploads show their state:

- **queued** — waiting for the single background worker;
- **scheduled** — queued with a future upload time; the queue shows how long until it runs;
- **running** — uploading;
- **done** — a link to the post when the platform returned one; `done · inbox` means the file reached the TikTok inbox and still needs finishing there;
- **failed** — the reason, with **Retry**;
- **cancelled** — stopped before upload finished, retryable.

Retryable failures back off up to an hour and are retried up to three times. A scheduler checks due jobs every 20 seconds, so a transient 429 or 503 does not need the app to be restarted. A job interrupted by a crash is returned to `retry` on the next launch with a message saying the app stopped; the finalize step checks with the platform before deciding whether the bytes already landed. The file path is kept, so retrying does not need a re-render.

**Retry** is for a `failed` or `cancelled` upload. A job that is still running cannot be retried, and neither can one that already reached `done`: posting the same file twice means a new render and a new job, so a retry can never duplicate a post.

Only one upload runs at a time, by the same resource governor that serializes analysis and rendering. Posting to several accounts on one platform queues one job per account; they upload in turn.

**Also post to** appears when the selected platform has more than one connected account. Every ticked account gets its own durable job and its own retry state, so a failure on one channel does not block the others.

A finished upload records the feature vector, signals and judge score the clip carried, so the post can join the performance model once its engagement settles. Posts imported from an existing channel have no such vector and only contribute the per-account baseline. See [Learning from your posts](Learning.md).

## What is not here

- **No multi-platform posting in one action.** One draft, one platform. Within that platform, **Also post to** fans the same upload out to other connected accounts; a cross-platform post still needs separate drafts.
- **No scheduling calendar.** Each publish form takes one time; there is no week view, no recurring slot and no bulk rescheduling.
- **TikTok and Instagram are gated by their app reviews.** TikTok Direct Post to a public audience needs an audited app; Instagram content publishing needs Meta app review. The adapters ship now, and their errors say when the platform has not granted the permission.
- **Instagram is public-only here.** The app does not offer a private Reel or a Story.
- **No title/hook generation for the platform.** Editing the draft text is manual; the hook and title come from the analysis.
- **No hosted callback.** Each user brings a developer app. That keeps tokens on the machine and keeps the project free of a credential relay.

Views and engagement are pulled back by the weekly loop or the **Sync** button on the Accounts tab; see [Learning from your posts](Learning.md).

---

Back to [Learning from your posts](Learning.md) · [Rendering and Export](Rendering-and-Export.md).
