// Rx Price Index Lite: the whole frontend. No build step, no framework.

const $ = (id) => document.getElementById(id);
let lastJob = null; // kept so the insurance filter can re-draw without asking again

// Insurance lives only in the page: the server never looks at it.
function planChips(place) {
  return place.accepts.map((plan) => `<span class="plan">${plan}</span>`).join("") || '<span class="muted">no plans</span>';
}

function takesPlan(place) {
  const plan = $("plan").value;
  return plan === "" || place.accepts.includes(plan);
}

function priceRow(place) {
  return `<tr><td>${place.name}</td><td>$${place.price.toFixed(2)}</td><td>${place.miles} mi</td><td>${planChips(place)}</td></tr>`;
}

// 1. On load: fill the price board and the plan list.
async function loadBoard() {
  const prices = await (await fetch("/api/prices")).json();
  const plans = new Set();
  let html = "";
  for (const [item, places] of Object.entries(prices)) {
    places.forEach((p) => p.accepts.forEach((plan) => plans.add(plan)));
    html += `<div class="card"><b>${item}</b><table>${places.map(priceRow).join("")}</table></div>`;
  }
  $("board").innerHTML = html;
  [...plans].sort().forEach((plan) => $("plan").add(new Option(plan, plan)));
}

// 2. Show a job: its steps, its summary and its top three places.
function showJob(job) {
  $("steps").innerHTML = job.steps.map((s) => `<li>${s}</li>`).join("");
  if (job.status === "running") $("steps").innerHTML += "<li class='muted'>working…</li>";
  $("summary").textContent = job.error || job.summary;
  const shown = job.results.filter(takesPlan).slice(0, 3);
  $("results").innerHTML = shown.map(priceRow).join("");
}

// 3. Ask: start a job on the server, then check on it every half second.
async function ask() {
  $("ask").disabled = true;
  $("steps").innerHTML = "<li class='muted'>starting…</li>";
  $("summary").textContent = "";
  $("results").innerHTML = "";
  try {
    const reply = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: $("question").value }),
    });
    if (!reply.ok) throw new Error((await reply.json()).detail);
    const { id } = await reply.json();
    while (true) {
      lastJob = await (await fetch(`/api/jobs/${id}`)).json();
      showJob(lastJob);
      if (lastJob.status !== "running") break;
      await new Promise((wait) => setTimeout(wait, 500));
    }
  } catch (error) {
    $("summary").textContent = `Something went wrong: ${error.message}`;
  }
  $("ask").disabled = false;
}

$("ask").addEventListener("click", ask);
$("plan").addEventListener("change", () => lastJob && showJob(lastJob));
loadBoard();
