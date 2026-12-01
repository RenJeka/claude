import { test, mock, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { db } from '../src/db.js';

globalThis.fetch = async () => ({ ok: true });
const { placeOrder } = await import('../src/orders.js');

beforeEach(async () => {
  await db.seed('customer:c1', { id: 'c1', name: 'Олена', email: 'olena@example.com', tier: 'gold', phone: '+380501112233', city: 'Київ' });
  await db.seed('customer:c2', { id: 'c2', name: 'Петро', email: 'petro@example.com', tier: 'basic', phone: '+380671112233', city: 'Львів' });
});

test('gold customer gets 10% and free delivery', async () => {
  const order = await placeOrder('c1', [{ sku: 'A', price: 600, qty: 2 }]);
  assert.deepEqual({ ...order, createdAt: 'X' }, {
    id: 'ord-1',
    customerId: 'c1',
    items: [{ sku: 'A', price: 600, qty: 2 }],
    subtotal: 1200,
    discount: 120,
    delivery: 0,
    total: 1080,
    createdAt: 'X',
    status: 'placed',
  });
});

test('basic customer pays delivery', async () => {
  const order = await placeOrder('c2', [{ sku: 'B', price: 300, qty: 1 }]);
  assert.deepEqual({ ...order, createdAt: 'X' }, {
    id: 'ord-2',
    customerId: 'c2',
    items: [{ sku: 'B', price: 300, qty: 1 }],
    subtotal: 300,
    discount: 0,
    delivery: 80,
    total: 380,
    createdAt: 'X',
    status: 'placed',
  });
});

test('basic customer exactly 1000 gets free delivery', async () => {
  const order = await placeOrder('c2', [{ sku: 'C', price: 500, qty: 2 }]);
  assert.equal(order.delivery, 0);
  assert.equal(order.total, 1000);
});

test('basic customer 999 pays delivery', async () => {
  const order = await placeOrder('c2', [{ sku: 'C', price: 333, qty: 3 }]);
  assert.equal(order.delivery, 80);
  assert.equal(order.total, 1079);
});

test('saves order to db', async () => {
  const spy = mock.method(db, 'saveOrder');
  await placeOrder('c2', [{ sku: 'B', price: 300, qty: 1 }]);
  assert.equal(spy.mock.calls.length, 1);
  assert.equal(spy.mock.calls[0].arguments[0].customerId, 'c2');
  spy.mock.restore();
});

test('empty cart', async () => {
  await assert.rejects(placeOrder('c1', []), { message: 'Кошик порожній' });
});

test('unknown customer', async () => {
  await assert.rejects(placeOrder('nobody', [{ sku: 'A', price: 1, qty: 1 }]), { message: 'Клієнта не знайдено' });
});

test('black friday promo', async () => {
  const order = await placeOrder('c2', [{ sku: 'D', price: 1000, qty: 1 }], 'BLACKFRIDAY');
  // only works in November!
  if (new Date().getMonth() === 10) {
    assert.equal(order.discount, 200);
  } else {
    assert.equal(order.discount, 0);
  }
});

test('email is sent', async () => {
  const calls = [];
  globalThis.fetch = async (url, opts) => { calls.push([url, opts]); return { ok: true }; };
  await placeOrder('c1', [{ sku: 'A', price: 100, qty: 1 }]);
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(calls.length, 1);
  assert.equal(calls[0][1].body, JSON.stringify({ to: 'olena@example.com', subject: 'Ваше замовлення прийнято', body: 'Сума: 170 грн' }));
});
