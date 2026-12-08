const button = document.getElementById('copy');
button.addEventListener('click', async () => {
  const text = document.getElementById('commands');
  try { await navigator.clipboard.writeText(text.textContent); button.textContent = 'Copied'; } catch {
    getSelection().selectAllChildren(text); // can't copy for them: select it
  }
  setTimeout(() => { button.textContent = 'Copy'; }, 2000);
});
