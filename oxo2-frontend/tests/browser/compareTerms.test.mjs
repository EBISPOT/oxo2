import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import process from 'node:process';
import { URL } from 'node:url';
import { chromium } from 'playwright';

let browser;
const base = process.env.UI_BASE_URL || 'http://localhost:20100';
before(async () => {
    browser = await chromium.launch({executablePath: process.env.BROWSER_EXECUTABLE || undefined});
});
after(async () => { await browser?.close(); });

const mapping = {
    mapping_id: 'comparison', mapping_set_id: 'example', inference_type: 'ASSERTED',
    subject_id: 'MONDO:0000001', subject_iri: 'http://purl.obolibrary.org/obo/MONDO_0000001', subject_label: 'Disease',
    predicate_id: 'skos:exactMatch', predicate_modifier: 'Not',
    object_id: 'DOID:4', object_iri: 'http://purl.obolibrary.org/obo/DOID_4', object_label: 'Disease or disorder',
};
const olsUrl = (ontology, iri) => `https://www.ebi.ac.uk/ols4/ontologies/${ontology}/classes/${encodeURIComponent(encodeURIComponent(iri))}`;

async function preparePage({record = mapping, objectStatus = 200, objectFound = true, mobile = false} = {}) {
    const page = await browser.newPage({viewport: mobile ? {width: 390, height: 844} : {width: 1600, height: 1000}});
    let status = objectStatus;
    const lookups = [];
    await page.route('**/api/**', route => {
        const path = new URL(route.request().url()).pathname;
        return route.fulfill({json: path.endsWith('/mappings/search')
            ? {mappings: {content: [record], totalElements: 1, totalPages: 1, number: 0, size: 10}}
            : path.endsWith('/support')
                ? {mappings: {content: [record], totalElements: 1, totalPages: 1, number: 0, size: 20}, justificationMethodCount: 1, assertedSourceCount: 1}
                : path.includes('/sssom/mappings/') ? record : []});
    });
    await page.route('https://www.ebi.ac.uk/ols4/api/terms?**', route => {
        const params = new URL(route.request().url()).searchParams;
        lookups.push(params);
        const subject = params.get('iri') === record.subject_iri || params.get('obo_id') === record.subject_id;
        return route.fulfill({status: subject ? 200 : status, json: {_embedded: {terms: subject ? [{
            iri: record.subject_iri, obo_id: record.subject_id, ontology_name: 'mondo', is_defining_ontology: true,
        }] : objectFound ? [{
            // Resolve an imported term in its actual OLS ontology, not its CURIE prefix.
            iri: record.object_iri, obo_id: record.object_id, ontology_name: 'efo', is_defining_ontology: false,
        }] : []}}});
    });
    await page.route('https://www.ebi.ac.uk/ols4/ontologies/**', route => route.fulfill({
        contentType: 'text/html', body: '<h1>OLS term details</h1><a href="/ols4/ontologies/mondo">Browse ontology</a>',
    }));
    // This integration has its own tests; keep external widget scripts out of these checks.
    await page.route('https://docbot-64c680.gitdocs.ebi.ac.uk/**', route => route.abort());
    await page.route('https://www.ebi.ac.uk/docbot/**', route => route.abort());
    return {page, lookups, recover: () => { status = 200; }};
}

test('comparison shows exact subject and object in independent OLS panes and restores focus', async () => {
    const {page, lookups} = await preparePage();
    try {
        await page.goto(`${base}/mapping/comparison`);
        const trigger = page.getByRole('button', {name: 'Compare terms in OLS', exact: true});
        assert.equal(await page.locator('iframe[title$="in OLS"]').count(), 0);
        await trigger.click();
        const dialog = page.getByRole('dialog', {name: 'Compare terms in OLS'});
        await dialog.getByText('Mapping: Not skos:exactMatch', {exact: true}).waitFor();
        const subject = dialog.locator('iframe[title="Subject in OLS"]');
        const object = dialog.locator('iframe[title="Object in OLS"]');
        await subject.waitFor();
        await object.waitFor();
        assert.equal(await subject.getAttribute('src'), olsUrl('mondo', mapping.subject_iri));
        assert.equal(await object.getAttribute('src'), olsUrl('efo', mapping.object_iri));
        // StrictMode may cancel and repeat the initial requests in development.
        assert.deepEqual(new Set(lookups.map(params => params.get('iri'))), new Set([mapping.subject_iri, mapping.object_iri]));
        const left = await subject.boundingBox();
        const right = await object.boundingBox();
        assert.ok(left.x + left.width <= right.x && Math.abs(left.y - right.y) < 1);
        assert.ok(left.height > 600);
        await Promise.all([
            page.waitForEvent('framenavigated', frame => frame.url().endsWith('/ontologies/mondo')),
            page.frameLocator('iframe[title="Subject in OLS"]').getByRole('link', {name: 'Browse ontology'}).click(),
        ]);
        assert.ok(page.frames().some(frame => frame.url().endsWith('/ontologies/mondo')));
        assert.ok(page.frames().some(frame => frame.url() === olsUrl('efo', mapping.object_iri)));
        await dialog.getByRole('button', {name: 'Reset subject to original term'}).click();
        await page.frameLocator('iframe[title="Subject in OLS"]').getByRole('heading', {name: 'OLS term details'}).waitFor();
        assert.ok(page.frames().some(frame => frame.url() === olsUrl('mondo', mapping.subject_iri)));
        const link = dialog.getByRole('link', {name: 'Open object in OLS in a new tab'});
        assert.equal(await link.getAttribute('href'), olsUrl('efo', mapping.object_iri));
        assert.equal(await link.getAttribute('target'), '_blank');
        await dialog.getByRole('button', {name: 'Close comparison'}).click();
        await dialog.waitFor({state: 'hidden'});
        assert.equal(await trigger.evaluate(el => el === el.ownerDocument.activeElement), true);
        assert.equal(await page.locator('iframe[title$="in OLS"]').count(), 0);
        assert.equal(page.url(), `${base}/mapping/comparison`);
    } finally { await page.close(); }
});

test('results comparison preserves search state and does not expand a grouped row', async () => {
    const record = {...mapping, group_members: JSON.stringify({total: 2, members: [mapping, {...mapping, mapping_id: 'second'}]})};
    const {page} = await preparePage({record});
    try {
        const path = '/search/MONDO%3A0000001?page=1&size=10&sort=subject_id&filter=object_label%3DDisease';
        await page.goto(`${base}${path}`);
        const trigger = page.getByRole('button', {name: 'Compare terms in OLS', exact: true});
        await trigger.click();
        const dialog = page.getByRole('dialog', {name: 'Compare terms in OLS'});
        await dialog.locator('iframe[title="Object in OLS"]').waitFor();
        await page.keyboard.press('Escape');
        await dialog.waitFor({state: 'hidden'});
        assert.equal(page.url(), `${base}${path}`);
        assert.equal(await trigger.evaluate(el => el === el.ownerDocument.activeElement), true);
        assert.equal(await page.getByRole('button', {name: 'Collapse', exact: true}).count(), 0);
    } finally { await page.close(); }
});

test('a missing OLS term leaves the other pane usable and retains its mapping identity', async () => {
    const {page} = await preparePage({objectFound: false});
    try {
        await page.goto(`${base}/mapping/comparison`);
        await page.getByRole('button', {name: 'Compare terms in OLS', exact: true}).click();
        const dialog = page.getByRole('dialog', {name: 'Compare terms in OLS'});
        await dialog.getByText('This term was not found in OLS.', {exact: false}).waitFor();
        await dialog.locator('iframe[title="Subject in OLS"]').waitFor();
        assert.equal(await dialog.locator('iframe').count(), 1);
        assert.equal(await dialog.getByRole('link', {name: /Open object/}).count(), 0);
        assert.ok(await dialog.getByText(mapping.object_id, {exact: true}).isVisible());
        assert.ok(await dialog.getByText(mapping.object_label, {exact: true}).isVisible());
    } finally { await page.close(); }
});

test('OLS failure can be retried independently', async () => {
    const {page, recover} = await preparePage({objectStatus: 503});
    try {
        await page.goto(`${base}/mapping/comparison`);
        await page.getByRole('button', {name: 'Compare terms in OLS', exact: true}).click();
        const dialog = page.getByRole('dialog', {name: 'Compare terms in OLS'});
        await dialog.getByRole('alert').waitFor();
        await dialog.locator('iframe[title="Subject in OLS"]').waitFor();
        recover();
        await dialog.getByRole('button', {name: 'Retry object lookup'}).click();
        await dialog.locator('iframe[title="Object in OLS"]').waitFor();
        assert.equal(await dialog.getByRole('alert').count(), 0);
    } finally { await page.close(); }
});

test('narrow screens stack the panes and allow scrolling without horizontal overflow', async () => {
    const {page} = await preparePage({mobile: true});
    try {
        await page.goto(`${base}/mapping/comparison`);
        await page.getByRole('button', {name: 'Compare terms in OLS', exact: true}).click();
        const dialog = page.getByRole('dialog', {name: 'Compare terms in OLS'});
        const subject = dialog.getByRole('region', {name: 'Subject', exact: true});
        const object = dialog.getByRole('region', {name: 'Object', exact: true});
        await dialog.locator('iframe[title="Object in OLS"]').waitFor();
        const first = await subject.boundingBox();
        const second = await object.boundingBox();
        assert.ok(first.y + first.height <= second.y);
        assert.ok(second.width <= 390);
        for (const pane of [subject, object]) {
            const bounds = await pane.boundingBox();
            const frame = await pane.locator('iframe').boundingBox();
            assert.ok(frame.height >= 448);
            assert.ok(frame.y + frame.height <= bounds.y + bounds.height, 'The entire iframe must fit inside its pane');
        }
        await object.scrollIntoViewIfNeeded();
        assert.equal(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth), true);
        await dialog.getByRole('button', {name: 'Close comparison'}).click();
        await dialog.waitFor({state: 'hidden'});
    } finally { await page.close(); }
});
