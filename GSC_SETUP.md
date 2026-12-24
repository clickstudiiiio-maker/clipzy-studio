# Clipzy Studio — Public Domain + Google Search Console (Hinglish Step-by-Step)

Creator: **Hariom Shakhya**

Current permanent public URL (free, live, HTTPS):
**https://clipzy-studio-bxp9.onrender.com**

Ye URL Google mein index ho sakta hai. Custom domain lene par bhi purana URL kaam karta rahega.

---

## Phase A — Abhi free URL ko Google par index karwana (domain kharide bina)

1. **https://search.google.com/search-console** kholo → Google account se login karo.
2. **Add property** → **URL prefix** chuno → `https://clipzy-studio-bxp9.onrender.com` daalo → Continue.
3. Verification method me **HTML file** chuno → Google aapko `googleXXXXXXXXXXXXXX.html` filename dega.
4. Render dashboard → **clipzy-studio** → **Environment** → ye variable add karo:
   - Key: `CLIPZY_GSC_VERIFY`
   - Value: `googleXXXXXXXXXXXXXX.html` (sirf filename, Google se copy ki hui)
   - **Manual Deploy** dabao.
   - Server automatically `https://clipzy-studio-bxp9.onrender.com/googleXXXXXXXXXXXXXX.html` par
     `google-site-verification: googleXXXXXXXXXXXXXX.html` serve karega.
   - (Alternative: **HTML tag** method chuno to `CLIPZY_GSC_META` = Google ka `content="..."` token set karo.)
5. Search Console me **Verify** dabao → verified ho jayega.
6. Left menu → **Sitemaps** → `sitemap.xml` submit karo. (`robots.txt` aur `sitemap.xml` pehle se live hain.)
7. **URL Inspection** se `/`, `/tools`, `/publish-setup` kholo → **Request Indexing** dabao.
8. 2 din se 2 hafte mein Google search mein `Clipzy Studio Hariom Shakhya`, `clipzy studio`,
   `youtube to shorts free`, `whisper captions` jaise queries par aana shuru ho jayega.

> Google indexing kabhi guarantee nahi hoti — hum sirf sitemap, canonical, JSON-LD (`author/creator: Hariom Shakhya`),
> FAQ aur meta tags sahi bana kar submission possible banate hain.

---

## Phase B — Apna custom domain lagana (optional, recommended for brand)

1. Kisi bhi registrar se domain kharido (GoDaddy / Namecheap / Cloudflare Registrar):
   Suggestions: `clipzy.in`, `clipzy.studio`, `clipzytools.com`, `hariomshakhya.com`.
2. Registrar ke **DNS Management** me ye records banao:

| Type | Name | Value |
|---|---|---|
| `CNAME` | `www` | `clipzy-studio-bxp9.onrender.com` |
| `CNAME` | `clipzy` | `clipzy-studio-bxp9.onrender.com` |

   Root domain (`@`) ke liye agar registrar ALIAS/ANAME support karta hai to usse
   `clipzy-studio-bxp9.onrender.com` par point karo; warna `www` par redirect set karo.
3. Render dashboard → service → **Settings** → **Custom Domains** → **Add Custom Domain** →
   `www.yourdomain.com` (ya `yourdomain.com`) daalo → DNS verify hone do (5–30 min) →
   Render free SSL certificate automatically lagata hai.
4. Canonical URLs + sitemap + robots + JSON-LD ko naye domain par switch karne ke liye:

```sh
cd clipzy-studio
python3 set_domain.py clipzy.in
git add -A && git commit -m "Switch canonical domain to clipzy.in" && git push
```

5. Search Console me **nayi property** `https://clipzy.in` add karo → DNS TXT verification
   (registrar me TXT record) → `sitemap.xml` submit → Request Indexing.

---

## SEO jo pehle se setup hai
- `<title>`, `<meta description>`, `<meta keywords>`, canonical URL, Open Graph tags
- JSON-LD `SoftwareApplication` with `"author"` + `"creator": "Hariom Shakhya"`
- `/robots.txt` (absolute Sitemap URL) + `/sitemap.xml` (`/`, `/tools`, `/publish-setup`)
- `/tools` par 26+ converter aur tool landing links (internal linking)
- FAQ + Hinglish "kaise chalta hai" content

## Cold-start note (Render free)
15 minute idle ke baad pehla request ~30–50 s leta hai. Google crawl kabhi-kabhi slow response par
retry karta hai — indexing ke liye 1–2 hafte wait karna normal hai. Paid Render Starter ($7/mo)
par instance hamesha awake rehta hai aur crawl/UX dono fast hote hain.
