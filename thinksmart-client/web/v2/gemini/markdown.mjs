// Offline browser builds. See vendor/*.LICENSE for notices.
import MarkdownIt from './vendor/markdown-it.mjs';
import hljs from './vendor/highlight.mjs';

const starfield = new URL('../assets/starfield-bg.webp', import.meta.url).href;
const md = new MarkdownIt({
  html: false,
  breaks: true,
  highlight(code, language) {
    if (!hljs.getLanguage(language) || code.length > 50000) return ''; // markdown-it escapes plain code.
    return hljs.highlight(code, {language, ignoreIllegals: true}).value;
  },
});
const {escapeHtml} = md.utils;
const rules = md.renderer.rules;

// Never interpret chat content as application routes, script URLs or local file paths.
md.validateLink = url => url === 'starfield-bg.webp' || /^https:\/\/[^/]/i.test(url);
rules.link_open = (tokens, i, options, env, renderer) => {
  const token = tokens[i];
  if (token.attrGet('href') === 'starfield-bg.webp') token.attrSet('href', starfield);
  token.attrSet('target', '_blank');
  token.attrSet('rel', 'noopener noreferrer');
  return renderer.renderToken(tokens, i, options);
};
rules.image = (tokens, i, options, env, renderer) => {
  const token = tokens[i];
  const alt = escapeHtml(renderer.renderInlineAsText(token.children, options, env) || '图片');
  const src = token.attrGet('src');
  // Showing a saved conversation must not contact a remote image host without a tap.
  if (src !== 'starfield-bg.webp') {
    return `<button class="gm-photo" data-src="${escapeHtml(src)}">查看图片 · ${alt}</button>`;
  }
  return `<button class="gm-photo" aria-label="放大${alt}"><img src="${escapeHtml(starfield)}" alt="${alt}"></button>`;
};
rules.table_open = () => '<div class="gm-table" tabindex="0" role="region" aria-label="表格"><table>';
rules.table_close = () => '</table></div>';

export function markdown(text) {
  return md.render(text);
}
