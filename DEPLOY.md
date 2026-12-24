# Clipzy Studio — Free Permanent Public Domain (GitHub + Render)

Google par search ho sake sucha **free permanent `https://...onrender.com`** domain pane ke liye 2 free accounts chahiye (GitHub + Render). Bina account ke ab anonymous permanent hosting band hai.

## Step 1 — GitHub Classic Token (2 min)
1. Login karo: https://github.com
2. Seedha kholo: https://github.com/settings/tokens/new
   (ya: top-right avatar → **Settings** → left sidebar **Developer settings** → **Personal access tokens** → **Tokens (classic)** → **Generate new token (classic)**)
3. **Note** mein likho: `clipzy`
4. **Expiration**: `No expiration` (ya 90 days)
5. **Select scopes** mein sirf **`repo`** ka tick laga do (poora repo block select ho jayega)
6. Neeche **Generate token** dabao
7. `ghp_...` se shuru hone wala token copy karo — **ye sirf ek baar dikhta hai**, isliye turant copy karke yahan/chat mein paste karo

## Step 2 — Render API Key (2 min)
1. https://dashboard.render.com par **Sign up / Log in** karo (**Continue with GitHub** se 1 click mein ho jayega)
2. Seedha kholo: https://dashboard.render.com/u/settings/api-keys
   (ya: top-right avatar → **Account Settings** → left sidebar **API Keys** → **Create API key**)
3. **Name**: `clipzy-deploy`, **Workspace**: apna personal workspace chuno
4. Permissions: **All** select karo (ya manually: **Services → Read & write**, **Environment variables and secret files → Read & write**, **Workspaces → Read & write**)
5. **Generate API key** dabao
6. `rnd_...` se shuru hone wali key copy karo — **sirf ek baar dikhti hai**

## Step 3 — Dono tokens yahan bhejo
Bas chat mein paste kar do:
```
GITHUB_TOKEN=ghp_...
RENDER_API_KEY=rnd_...
```
Main sab automatic kar dunga:
- `clipzy-studio` public GitHub repo banakar code push karunga
- Render par free Docker Web Service (`https://clipzy-studio-bxp9.onrender.com`) create karunga
- Whisper model Docker build mein download hoga (repo halka rahega)
- Health check `/api/health`, `robots.txt`, `sitemap.xml`, SEO meta + JSON-LD pehle se set hain

## Khud chalana ho to
```sh
cd clipzy-studio
GITHUB_TOKEN=ghp_... RENDER_API_KEY=rnd_... python3 deploy.py
```

## Free tier notes
- Render free service 15 min idle ke baad sleep karti hai; pehla request ~30-50 sec le sakta hai.
- Free plan: 0.5 CPU / 512 MB RAM. Whisper ek alag short-lived child process mein chalta hai taaki server RAM ~25 MB rahe.
- Har naya deploy ~10-15 min build (Node 22 + Whisper model download).
- Domain permanent hai; Google indexing ke liye https://search.google.com/search-console par `https://clipzy-studio.onrender.com` add karke `sitemap.xml` submit karo (ya wait karo, Google khud crawl karega).
