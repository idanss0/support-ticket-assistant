const form = document.getElementById("ticket-form");
const statusEl = document.getElementById("status");
const resultEl = document.getElementById("result");
const button = document.getElementById("send");

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = document.getElementById("ticket-text").value.trim();
  button.disabled = true;
  statusEl.textContent = "שולח...";
  resultEl.hidden = true;
  try {
    const res = await fetch(`${window.API_URL}/tickets`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!res.ok) throw new Error(`שגיאה מהשרת (${res.status})`);
    const data = await res.json();
    document.getElementById("category").textContent = data.category;
    document.getElementById("urgency").textContent = data.urgency;
    document.getElementById("urgency").className = `urgency-${data.urgency}`;
    document.getElementById("answer").textContent = data.answer;
    const list = document.getElementById("sources");
    list.replaceChildren(...data.sources.map((s) => {
      const li = document.createElement("li");
      li.textContent = `${s.doc}, עמוד ${s.page}`;
      return li;
    }));
    resultEl.hidden = false;
    statusEl.textContent = "";
  } catch (err) {
    statusEl.textContent = err.message || "השרת לא זמין";
  } finally {
    button.disabled = false;
  }
});
