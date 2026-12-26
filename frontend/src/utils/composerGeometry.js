export function growComposer(input) {
  if (!input || input.visual) return;
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 120) + 'px';
}
