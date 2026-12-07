document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("generator-form");
  const generateButton = document.getElementById("generate-button");
  const formMessage = document.getElementById("form-message");
  const results = document.getElementById("results");
  const resultSummary = document.getElementById("result-summary");
  const articleList = document.getElementById("article-list");
  const rssOutput = document.getElementById("rss-output");

  function showMessage(message, isError = false) {
    formMessage.textContent = message;
    formMessage.className = isError ? "form-message error" : "form-message";
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    results.classList.add("hidden");
    generateButton.disabled = true;
    generateButton.querySelector("span").textContent = "Finding articles…";
    showMessage("Checking the website and collecting article links.");

    const formData = new FormData(form);
    try {
      const response = await fetch("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          website_url: formData.get("website_url"),
          publisher_name: formData.get("publisher_name"),
          publisher_email: formData.get("publisher_email"),
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not generate the feed.");
      }

      rssOutput.textContent = data.feed_xml;
      articleList.replaceChildren();
      data.articles.forEach((article) => {
        const item = document.createElement("li");
        const link = document.createElement("a");
        link.href = article.link;
        link.textContent = article.title;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        item.appendChild(link);
        articleList.appendChild(item);
      });

      resultSummary.textContent =
        `${data.site_title || "Your website"} · ${data.articles.length} ` +
        `${data.articles.length === 1 ? "article" : "articles"} found`;
      if (data.articles.length === 0) {
        const emptyItem = document.createElement("li");
        emptyItem.textContent = "No article links were found on this page.";
        articleList.appendChild(emptyItem);
      }
      results.classList.remove("hidden");
      showMessage("Feed generated successfully.");
    } catch (error) {
      showMessage(error.message || "Could not generate the feed. Please try again.", true);
    } finally {
      generateButton.disabled = false;
      generateButton.querySelector("span").textContent = "Generate my feed";
    }
  });

  document.getElementById("copy-button").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(rssOutput.textContent);
      showMessage("RSS XML copied to your clipboard.");
    } catch (error) {
      showMessage("Could not access the clipboard. Select and copy the XML preview instead.", true);
    }
  });

  document.getElementById("download-button").addEventListener("click", () => {
    const blob = new Blob([rssOutput.textContent], { type: "application/rss+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const downloadLink = document.createElement("a");
    downloadLink.href = url;
    downloadLink.download = "feed.xml";
    document.body.appendChild(downloadLink);
    downloadLink.click();
    downloadLink.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
});
