# Frontend browser checks

Run the frontend development server on port 20100, then run:

```sh
npx playwright install chromium
npm run test:browser
```

The checks stub backend responses in the browser and do not need a dataload or backend.
Set `UI_BASE_URL` to test a different frontend URL. Set `BROWSER_EXECUTABLE` to use an
already installed Chrome/Chromium instead of Playwright's downloaded browser.

`docbot.test.mjs` stubs the external DocBot SDK and blocks DocBot service calls. It checks that
route changes preserve the widget and that navigation and the standalone help link remain usable
when the external assets fail. It also checks that embedding OxO in same-origin or cross-origin
iframes creates no DocBot widget and requests none of its assets or services, while navigation and
the standalone help link still work. These checks do not require DocBot to allowlist localhost.

`download.test.mjs` checks visible HTTP/network download errors, the disabled preparation state,
and retrying the same search to save the returned TSV. Export responses are stubbed; these checks
do not need Solr or the backend.
