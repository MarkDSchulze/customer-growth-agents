// Refreshes the README screenshots in docs/media from a running, freshly reset demo.
//
//   make local                                              # API on :8000
//   npm run build && npm run start                          # console on :3000 (this directory)
//   uv run python scripts/demo_reset.py --target local --mature-cohort
//   node scripts/capture-screenshots.mjs                    # this directory
//
// Uses the pre-installed Chromium when PLAYWRIGHT_CHROMIUM_EXECUTABLE is set.
import {chromium} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {resolve} from 'node:path';

const root = resolve('../..');
const out = name => resolve(root, 'docs/media', `${name}.png`);
const base = process.env.CONSOLE_URL ?? 'http://127.0.0.1:3000';
const token = execFileSync(resolve(root, '.venv/bin/python'), ['scripts/mint_token.py'], {cwd: root, encoding: 'utf8'}).trim();

const browser = await chromium.launch({
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
});
const page = await browser.newPage({viewport: {width: 1600, height: 1000}, deviceScaleFactor: 1, colorScheme: 'light'});
const nav = name => page.getByRole('navigation', {name: 'Main navigation'}).getByRole('button', {name, exact: true});
const settle = () => page.waitForTimeout(600);
const shot = async name => { await settle(); await page.screenshot({path: out(name)}); console.log('wrote', out(name)); };

async function inspect(search, who, cohort = false) {
  await nav('Workflows').click();
  await page.getByLabel('Include experiment cohort').setChecked(cohort);
  await page.getByLabel('Search').fill(search);
  await page.getByRole('button', {name: `Inspect ${who}`, exact: true}).click();
  return page.getByRole('region', {name: 'Workflow details'});
}
async function close() {
  await page.getByRole('button', {name: 'Close workflow details'}).click();
}

await page.goto(base, {waitUntil: 'networkidle'});
await page.getByLabel('Local access token').fill(token);
await page.getByRole('button', {name: 'Connect workspace'}).click();
await page.getByText('Policy controls active').waitFor();
await page.getByRole('heading', {name: 'Scenario library'}).waitFor();
await shot('console-overview');

// Decision flow: Daniel's cart promotion stops at the policy gateway.
let detail = await inspect('Daniel', 'Daniel Okafor Abandoned cart');
await detail.getByRole('list', {name: 'Decision flow'}).scrollIntoViewIfNeeded();
await shot('console-decision');
await close();

// Context used, and the personalized message with its AI disclosure.
detail = await inspect('Maya', 'Maya Chen Abandoned cart');
const marketing = detail.locator('details.context-bundle').filter({has: page.locator('.domain-chip', {hasText: 'Marketing'})});
await marketing.locator('summary').click();
await detail.getByRole('heading', {name: 'Context used'}).evaluate(h => h.scrollIntoView({block: 'start'}));
await shot('console-context');
await detail.getByRole('figure', {name: 'Personalized message'}).scrollIntoViewIfNeeded();
await shot('console-message');
await close();

// A message carrying an approved offer, verbatim (a treatment-arm cohort customer).
await nav('Workflows').click();
await page.getByLabel('Include experiment cohort').setChecked(true);
await page.getByLabel('Search').fill('Reese');
const candidates = page.getByRole('button', {name: 'Inspect Reese Ibarra Abandoned cart', exact: true});
let offerFound = false;
for (let i = 0; i < await candidates.count() && !offerFound; i++) {
  await candidates.nth(i).click();
  detail = page.getByRole('region', {name: 'Workflow details'});
  await detail.getByRole('heading', {name: 'Recommendations and decisions'}).waitFor();
  const offer = detail.getByText(/code TRAIL10/);
  if (await offer.count()) {
    await detail.getByRole('figure', {name: 'Personalized message'}).scrollIntoViewIfNeeded();
    await shot('console-offer');
    offerFound = true;
  }
  await close();
}
if (!offerFound) throw new Error('No cohort message with an approved offer found');

await nav('Agents').click();
await page.getByRole('heading', {name: 'Agent registry', level: 1}).waitFor();
await shot('console-agents');

await nav('Customers').click();
await page.getByLabel('Customer', {exact: true}).selectOption({label: 'Priya Raman'});
const used = page.getByRole('region', {name: 'Data used'});
await used.scrollIntoViewIfNeeded();
await shot('console-trust');

await nav('Value').click();
await page.getByRole('heading', {name: 'Value and AI cost', level: 1}).waitFor();
await shot('console-value');

await nav('Evals').click();
await page.getByRole('region', {name: 'Evaluation summary'}).waitFor();
await shot('console-evals');

await page.getByRole('navigation', {name: 'Main navigation'}).getByRole('button', {name: /^Governance/}).click();
await page.getByRole('heading', {name: 'Approved offers'}).scrollIntoViewIfNeeded();
await shot('console-offers-policy');

await nav('Integrations').click();
await page.getByRole('heading', {name: /AI models/}).first().scrollIntoViewIfNeeded();
await shot('console-models');

await nav('Commerce').click();
await page.getByRole('region', {name: 'Agent channel'}).scrollIntoViewIfNeeded();
await shot('console-agent-commerce');

await browser.close();
