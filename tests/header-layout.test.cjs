const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const css=fs.readFileSync('frontend/header-layout.css','utf8');
const js=fs.readFileSync('frontend/header-layout.js','utf8');

test('header has a fixed row height and sticky scroll offset',()=>{
  assert.match(css,/position:sticky!important;top:0!important;z-index:40!important/);
  assert.match(css,/height:64px!important;min-height:64px!important;max-height:64px!important/);
  assert.match(css,/scroll-padding-top:\s*76px/);
  assert.match(css,/header-scrolled/);
  assert.doesNotMatch(css,/header-scrolled[^{}]*\{[^}]*height:/);
});
test('narrow containers use the search trigger and compact role label',()=>{
  assert.match(css,/@container \(max-width:900px\)/);
  assert.match(css,/@container \(max-width:420px\)/);
  assert.match(css,/\.header-mode-label \{display:none\}/);
  assert.match(css,/minmax\(0,1fr\)/);
  assert.match(css,/text-overflow:ellipsis/);
  assert.match(js,/getElementById\('searchgo'\)/);
});
test('header keeps its controls while motion lives in appearance',()=>{
  assert.match(js,/leading.append\(menu,brand\)/);
  assert.match(js,/header.append\(actions\)/);
  assert.doesNotMatch(js,/scene-toggle|append\(motion\)/);
  assert.match(fs.readFileSync('frontend/app.js','utf8'),/appearance-motion-slot/);
  assert.match(fs.readFileSync('frontend/background.js','utf8'),/querySelector\('\.appearance-motion-slot'\)/);
  assert.match(js,/Account menu/);
});

test("motion controls outside Appearance are hidden",()=>{
  const scene=fs.readFileSync("frontend/scene-upgrade.css","utf8");
  assert.match(scene,/\.scene-toggle:not\(\.appearance-motion-slot \.scene-toggle\)\s*\{\s*display:\s*none\s*!important/);
});

test('header has full-width square opaque edges and stable scroll geometry',()=>{
  assert.match(css,/overflow-x:clip!important;overflow-y:visible!important/);
  assert.match(css,/width:100%!important;max-width:none!important;box-sizing:border-box!important/);
  assert.match(css,/border-radius:0!important/);
  assert.match(css,/background-color:#f3f4f6!important/);
  assert.match(css,/backdrop-filter:none!important/);
  assert.match(css,/transition:background-color 220ms ease/);
  assert.match(css,/border:0!important;box-shadow:none!important/);
  assert.doesNotMatch(css,/border-bottom:\s*1px solid|box-shadow:inset/);
});

test('pickup and profile navigation have distinct SVG artwork',()=>{
  const app=fs.readFileSync('frontend/app.js','utf8');
  assert.match(app,/requests:'<path d="m3 8\.5 7-3\.5 7 3\.5/);
  assert.match(app,/M20 18V8m-3 3 3-3 3 3/);
  assert.match(app,/profile:'<rect x="3" y="4\.5" width="18" height="15" rx="3"/);
  assert.match(app,/\.tabs \.tab\[data-tab="requests"\] span\{color:#137d76;background:#dff3ef\}/);
  assert.match(app,/\.tabs \.tab\[data-tab="profile"\] span\{color:#4f5798;background:#e8e9f8\}/);
});

test('the 3D background control is mounted only in Appearance & Themes',()=>{
  const app=fs.readFileSync('frontend/app.js','utf8');
  const background=fs.readFileSync('frontend/background.js','utf8');
  assert.match(app,/className='appearance-motion-slot'/);
  assert.match(background,/querySelector\('\.appearance-motion-slot'\)/);
  assert.match(background,/3D background: off/);
  assert.match(background,/Toggle 3D background/);
  assert.doesNotMatch(fs.readFileSync('frontend/header-layout.js','utf8'),/scene-toggle/);
});
