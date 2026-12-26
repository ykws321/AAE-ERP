// Стили макета уходят внутрь страницы: телефон рисует её после 1 ответа сервера, а не после 3 (W02).
// Адреса в стилях начинаются с «/», поэтому место стиля на них не влияет.
export function inlineStyles(html, read) {
  return html.replace(/<link rel="stylesheet" href="(\/[^"]+\.css)">/g, (_, path) => {
    const css = read(path);
    if (/<\/style/i.test(css)) throw new Error(`${path}: стиль закрывает свой тег`);
    return `<style>${css}</style>`;
  });
}
