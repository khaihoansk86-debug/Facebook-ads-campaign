// Standalone Facebook Page Scanner (chạy trực tiếp trong Chrome DevTools / CDP / Playwright)
// Kết quả trả về đúng chuẩn payload cho POST http://127.0.0.1:8897/api/page-audits/ingest
// hoặc MCP tool `ingest_page_scan`.
async function scanFacebookPageForAds({
  limit = 25,
  scrollRounds = 4,
  ingestUrl = "",
  autoAnalyze = true,
} = {}) {
  const waitMs = (ms) => new Promise((r) => setTimeout(r, ms));
  const parseCount = (raw) => {
    const s = String(raw || "").trim().toUpperCase().replace(",", ".");
    const m = s.match(/([\d.]+)\s*([KMB])?/);
    if (!m) return 0;
    const n = parseFloat(m[1]) || 0;
    const mult = m[2] === "B" ? 1e9 : m[2] === "M" ? 1e6 : m[2] === "K" ? 1e3 : 1;
    return Math.round(n * mult);
  };

  const capped = Math.max(1, Math.min(Number(limit) || 25, 60));
  const rounds = Math.max(0, Math.min(Number(scrollRounds) || 4, 10));

  for (let i = 0; i < rounds; i++) {
    window.scrollBy({ top: Math.round(window.innerHeight * 0.85), behavior: "smooth" });
    await waitMs(1100);
  }

  const h1 = document.querySelector("h1");
  const pageName = (h1?.innerText || document.title || "").replace(/\s*\|\s*Facebook.*$/i, "").trim().slice(0, 140);
  const bodyText = (document.body?.innerText || "").replace(/\s+/g, " ");
  const followersM = bodyText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:người theo dõi|followers)/i);
  const likesM = bodyText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt thích|likes)/i);

  const posts = [];
  const seen = new Set();
  const articles = [...document.querySelectorAll('div[role="article"]')];

  for (const art of articles) {
    if (posts.length >= capped) break;
    const rawText = (art.innerText || "").replace(/\s+/g, " ").trim();
    if (rawText.length < 15) continue;

    let postUrl = "";
    let postId = "";
    let videoId = "";
    let mediaType = "text";

    for (const a of art.querySelectorAll("a[href]")) {
      const href = a.getAttribute("href") || "";
      const full = href.startsWith("http") ? href : ("https://www.facebook.com" + href);
      const reelM = full.match(/facebook\.com\/reel\/(\d+)/i);
      const videoM = full.match(/facebook\.com\/(?:[^/]+\/videos|watch\/\?v=)(\d+)/i);
      const postM = full.match(/facebook\.com\/[^/]+\/posts\/([^/?#]+)/i);
      const pfbidM = full.match(/(pfbid[0-9A-Za-z]+)/);
      const storyM = full.match(/story_fbid=(\d+)/i);

      if (reelM) {
        postUrl = `https://www.facebook.com/reel/${reelM[1]}/`;
        videoId = reelM[1];
        postId = reelM[1];
        mediaType = "reel";
        break;
      }
      if (videoM) {
        postUrl = full.split("?")[0];
        videoId = videoM[1];
        postId = videoM[1];
        mediaType = "video";
        break;
      }
      if (postM || storyM || pfbidM) {
        postUrl = full.split("?")[0];
        postId = (postM && postM[1]) || (storyM && storyM[1]) || (pfbidM && pfbidM[1]) || "";
        break;
      }
    }

    const imageUrls = [];
    for (const img of art.querySelectorAll("img[src]")) {
      const src = img.getAttribute("src") || "";
      if (!/^https?:\/\//i.test(src)) continue;
      if (/emoji\.php|rsrc\.php|static\.xx\.fbcdn\.net\/images\/emoji/i.test(src)) continue;
      const w = img.naturalWidth || img.width || 0;
      const h = img.naturalHeight || img.height || 0;
      if ((w && w < 120) || (h && h < 120)) continue;
      if (!imageUrls.includes(src)) imageUrls.push(src);
      if (imageUrls.length >= 6) break;
    }

    if (mediaType === "text") {
      if (art.querySelector("video")) mediaType = "video";
      else if (imageUrls.length > 0) mediaType = "photo";
    }

    const dedupKey = postUrl || rawText.slice(0, 90);
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);

    const reactM = rawText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt thích|cảm xúc|reactions?)/i);
    const cmtM = rawText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:bình luận|comments?)/i);
    const shareM = rawText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt chia sẻ|chia sẻ|shares?)/i);
    const viewM = rawText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt xem|views?)/i);

    posts.push({
      post_url: postUrl,
      post_id: postId,
      video_id: videoId,
      media_type: mediaType,
      caption: rawText.slice(0, 1500),
      image_urls: imageUrls,
      reactions: reactM ? parseCount(reactM[1]) : 0,
      comments: cmtM ? parseCount(cmtM[1]) : 0,
      shares: shareM ? parseCount(shareM[1]) : 0,
      views: viewM ? parseCount(viewM[1]) : 0,
    });
  }

  const payload = {
    source: "chrome_cdp_scanner",
    page_name: pageName,
    page_url: window.location.href.split("?")[0],
    followers: followersM ? parseCount(followersM[1]) : 0,
    likes: likesM ? parseCount(likesM[1]) : 0,
    auto_analyze: !!autoAnalyze,
    posts,
  };

  if (ingestUrl) {
    const resp = await fetch(ingestUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return { ingested: resp.ok, status: resp.status, response: await resp.json().catch(() => ({})), payload };
  }
  return payload;
}
