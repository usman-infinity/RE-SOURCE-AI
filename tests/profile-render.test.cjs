const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../frontend/app.js'), 'utf8');
const component = source.slice(source.indexOf('  function profileFallback('), source.indexOf('  function Frame('));

function renderProfile(role) {
  const account = { role, org_name: 'Test organization', email: 'team@example.test', location: 'Karachi', status: 'APPROVED' };
  let stateIndex = 0;
  const React = {
    Fragment: Symbol('Fragment'),
    createElement: (type, props, ...children) => ({ type, props, children }),
    useState: initial => {
      const index = stateIndex++;
      const value = typeof initial === 'function' ? initial() : initial;
      return [index === 3 ? false : value, () => {}];
    },
    useEffect: () => {},
  };
  const Frame = ({title, sub, children}) => [title, sub, children];
  const context = { React, h: React.createElement, Frame, authUser: account, window: {} };
  vm.runInNewContext(component + '\nthis.ProfileView = ProfileView;', context);
  return context.ProfileView({ role });
}

function textContent(node) {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node !== 'object') return String(node);
  if (Array.isArray(node)) return node.map(textContent).join(' ');
  return [typeof node.type === 'function' ? textContent(node.type({...node.props, children: node.children})) : '', ...node.children.map(textContent)].join(' ');
}

test('donor profile renders identity and pickup preferences', () => {
  const text = textContent(renderProfile('donor'));
  assert.match(text, /Test organization/);
  assert.match(text, /Donor/);
  assert.match(text, /Pickup & surplus preferences/);
  assert.match(text, /Pending pickup requests/);
});

test('NGO profile renders identity and receiving capabilities', () => {
  const text = textContent(renderProfile('ngo_shelter'));
  assert.match(text, /Test organization/);
  assert.match(text, /Verified NGO\/Shelter/);
  assert.match(text, /Verification & receiving capabilities/);
  assert.match(text, /Registration \/ license ID/);
});
