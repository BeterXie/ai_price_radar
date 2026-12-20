import assert from "node:assert/strict";
import test from "node:test";
import { spawnSync } from "node:child_process";
import { offerClickInit, quoteAvailable, quoteInventory, quoteProductHref, quoteStockState, searchClickContext } from "../lib/brand-quotes.ts";

test("quote inventory distinguishes unavailable, unconfirmed, unknown and numeric stock", () => {
  assert.equal(quoteInventory({ stock_status: "unavailable", stock_count: 0 }), "已下架/不可用");
  assert.equal(quoteInventory({ stock_status: "out_of_stock", stock_count: 0 }), "缺货");
  assert.equal(quoteInventory({ stock_status: "in_stock", stock_state: "unconfirmed", stock_count: 5 }), "待确认");
  assert.equal(quoteStockState({ stock_status: "in_stock", stock_state: "unconfirmed" }), "unconfirmed");
  assert.equal(quoteAvailable({ stock_status: "in_stock", stock_state: "unconfirmed" }), false);
  assert.equal(quoteAvailable({ stock_status: "in_stock", stock_state: "in_stock" }), true);
  assert.equal(quoteInventory({ stock_status: "in_stock", stock_count: null }), "有货 · 数量未提供");
  assert.equal(quoteInventory({ stock_status: "in_stock", stock_count: 7 }), "有货 · 7");
  assert.equal(quoteInventory({ stock_status: "unknown", stock_count: null }), "库存未知");
});

test("searchClickContext and offerClickInit validate query/position attribution", () => {
  assert.deepEqual(searchClickContext("q=gemini+pro&in_stock=true", 3), { q: "gemini pro", position: 3 });
  assert.equal(searchClickContext("in_stock=true", 1), undefined);
  assert.equal(searchClickContext("q=   ", 1), undefined);
  assert.equal(searchClickContext("q=gemini", 0), undefined);
  assert.equal(searchClickContext("q=gemini", 501), undefined);
  assert.equal(searchClickContext("q=" + "a".repeat(101), 1), undefined);
  assert.equal(offerClickInit(undefined).body, undefined);
  assert.equal(offerClickInit({ q: "gemini", position: 2 }).body, JSON.stringify({ q: "gemini", position: 2 }));
  assert.equal(offerClickInit({ q: "gemini", position: 2 }).headers, undefined);
});

test("product navigation preserves offer filters without carrying pagination or another product", () => {
  const href = quoteProductHref("claude-pro", "brand=OpenAI&product=chatgpt-plus&offset=60&snapshot=8610&limit=30&delivery_type=account&in_stock=true&comparable=true");
  const url = new URL(href, "https://aisi.plus");
  assert.equal(url.pathname, "/products/claude-pro");
  assert.deepEqual([...url.searchParams], [["delivery_type", "account"], ["in_stock", "true"]]);
  assert.equal(new URL(quoteProductHref("claude-pro", ""), "https://aisi.plus").searchParams.get("comparable"), "false");
});

for (const site of ["pricememo", "aiprice", "aisi", "pricein", "openprice"]) {
  test(`${site}: the visible price and inventory belong to the linked seller`, () => {
    const script = `
      import React from 'react';
      import {renderToStaticMarkup} from 'react-dom/server';
      import {createRequire} from 'node:module';
      const require=createRequire(import.meta.url);
      const {BrandQuotes}=require('./components/brand-quotes.tsx');
      const offer={id:5,shop_name:'Visible merchant',shop_token:'merchant',original_name:'Monthly plan',delivery_type:'subscription_recharge',service_period:'one_month',price:'88.00',currency:'CNY',stock_status:'in_stock',stock_count:3,is_comparable:true,is_trusted_price:true,source_url:'https://example.com/item-5',source_platform_label:'Public source',observed_at:'2026-11-11T00:00:00Z'};
      const group={product_slug:'claude-pro',product_name:'Claude Pro',fingerprint:'sample',representative:offer,shop_count:2,offer_count:2,lowest_price:'66.00',in_stock_count:999};
      process.stdout.write(renderToStaticMarkup(React.createElement(BrandQuotes,{groups:[group],footer:null})));
    `;
    const result=spawnSync(process.execPath,["--import","tsx","--input-type=module","-e",script],{cwd:new URL("..",import.meta.url),encoding:"utf8",env:{...process.env,NEXT_PUBLIC_SITE_ID:site}});
    assert.equal(result.status,0,result.stderr);
    assert.match(result.stdout,/88\.00/);
    assert.match(result.stdout,/有货 · <b\b[^>]*>3<\/b>/);
    assert.match(result.stdout,/aria-haspopup="dialog"/);
    assert.doesNotMatch(result.stdout,/href="https:\/\/example.com\/item-5"/);
    assert.match(result.stdout,/Visible merchant/);
    if (site === "pricememo") {
      assert.match(result.stdout,/<span class="quote-label-full">去原站下单<\/span><span class="quote-label-short" aria-hidden="true">选店 · 2 家<\/span><svg/);
      assert.match(result.stdout,/quote-market-table/);
      assert.match(result.stdout,/同款 <b\b[^>]*>2<\/b> 家/);
      assert.match(result.stdout,/<span class="quote-label-full">商品详情<\/span><span class="quote-label-short" aria-hidden="true">详情<\/span><\/button>/);
    } else {
      assert.match(result.stdout,/>去原站下单<svg/);
      if (site === "aiprice") {
        assert.match(result.stdout,/quote-market-table/);
        assert.match(result.stdout,/同款 <b\b[^>]*>2<\/b> 家/);
        assert.match(result.stdout,/>商品详情<\/button>/);
      }
    }
    assert.match(result.stdout,/官方直充 \/ 代充/);
    assert.doesNotMatch(result.stdout,/66\.00|有货 · 999|<details/);
  });
}

test("pricememo standalone QuoteDetails never duplicates responsive short labels", () => {
  const script = `
    import React from 'react';
    import {renderToStaticMarkup} from 'react-dom/server';
    import {createRequire} from 'node:module';
    const require=createRequire(import.meta.url);
    const {QuoteDetails}=require('./components/brand-quotes.tsx');
    const offer={id:9,shop_name:'Solo Shop',shop_token:'solo',original_name:'Pro Plan',delivery_type:'card_code',service_period:'unknown',warranty:'none',auto_delivery:true,price:'20.00',currency:'CNY',stock_status:'in_stock',stock_count:2,is_comparable:true,is_trusted_price:false,risk_flags:[],source_url:'https://example.com/item-9',source_platform_label:'Public source',observed_at:'2026-11-11T00:00:00Z'};
    process.stdout.write(renderToStaticMarkup(React.createElement(QuoteDetails,{quote:{offer,slug:'chatgpt-pro-100',name:'ChatGPT Pro 100'},view:'description',filterQuery:'',standalone:true})));
  `;
  const result = spawnSync(process.execPath, ["--import", "tsx", "--input-type=module", "-e", script], {
    cwd: new URL("..", import.meta.url),
    encoding: "utf8",
    env: { ...process.env, NEXT_PUBLIC_SITE_ID: "pricememo" },
  });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, />去原站下单<svg/);
  assert.match(result.stdout, />价格偏离同类报价<\/span>/);
  assert.doesNotMatch(result.stdout, /quote-label-short/);
});
