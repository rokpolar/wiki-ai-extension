/* No page messages or cookies are read by this popup. */
const output = document.getElementById("message");
async function act(action) {
  try {
    const token = document.getElementById("token").value.trim();
    if (token) await browser.storage.local.set({token});
    const [tab] = await browser.tabs.query({active: true, currentWindow: true});
    const result = await browser.runtime.sendMessage({action, tabId: tab.id});
    output.textContent = JSON.stringify(result, null, 2);
  } catch (error) { output.textContent = String(error.message || error); }
}
for (const action of ["start", "stop", "status"])
  document.getElementById(action).addEventListener("click", () => act(action));
