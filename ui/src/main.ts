import { createApp } from 'vue';
import { applyOrcaTheme, installOrcaUI } from '@orca-plugins/ui-foundation/src';
import App from './App.vue';

const app = createApp(App);
const locale = document.documentElement.lang === 'pt-BR' ? 'pt-BR' : 'en';
installOrcaUI(app, locale, 'teal');

const preference = matchMedia('(prefers-color-scheme: dark)');
const probe = document.createElement('div');
probe.style.cssText = 'position:absolute;visibility:hidden;background:var(--orca-bg,transparent)';
document.body.append(probe);
function followTheme() {
  const [r, g, b, a] = getComputedStyle(probe).backgroundColor.match(/[\d.]+/g)?.map(Number) ?? [];
  const dark = b !== undefined && a !== 0 ? r * 0.299 + g * 0.587 + b * 0.114 < 128 : preference.matches;
  if (document.documentElement.dataset.orcaUiTheme !== (dark ? 'dark' : 'light')) {
    applyOrcaTheme(dark ? 'dark' : 'light');
  }
}
followTheme();
preference.addEventListener('change', followTheme);
setInterval(followTheme, 3000);
app.mount('#app');
