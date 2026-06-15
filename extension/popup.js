const SERVER = "http://127.0.0.1:19901";
const btn = document.getElementById("btn");
const status = document.getElementById("status");
const link = document.getElementById("link");

btn.addEventListener("click", async () => {
  btn.disabled = true;
  status.textContent = "正在抓取标签页...";
  status.className = "";
  link.style.display = "none";

  try {
    const tabs = await chrome.tabs.query({ currentWindow: true });
    const payload = tabs.map((t, i) => ({
      url: t.url,
      title: t.title,
      favicon: t.favIconUrl || "",
      windowIndex: t.windowId,
      tabIndex: t.index
    }));

    const resp = await fetch(SERVER + "/api/tabs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tabs: payload })
    });

    if (!resp.ok) {
      throw new Error("HTTP " + resp.status + " " + resp.statusText);
    }

    const data = await resp.json();
    status.textContent = `已抓取 ${tabs.length} 个标签页，新增 ${data.added} 个未分组网页`;
    status.className = "";
    link.style.display = "block";
  } catch (err) {
    if (err.message.includes("Failed to fetch") || err.message.includes("NetworkError")) {
      status.textContent = "请先启动本地服务 (python server/app.py)";
    } else {
      status.textContent = "错误: " + err.message;
    }
    status.className = "error";
  } finally {
    btn.disabled = false;
  }
});

link.addEventListener("click", (e) => {
  e.preventDefault();
  chrome.tabs.create({ url: SERVER + "/" });
});
