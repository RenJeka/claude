import { db } from './db.js';
import { sendEmail } from './notifier.js';
import { TEXTS } from './texts.js';

let counter = 0;

export async function placeOrder(customerId, items, promoCode) {
  if (!items.length) throw new Error(TEXTS.emptyCart);
  const customer = await db.getCustomer(customerId);
  if (!customer) throw new Error(TEXTS.unknownCustomer);

  let subtotal = 0;
  for (const it of items) subtotal += it.price * it.qty;

  let discount = 0;
  if (customer.tier === 'gold') discount += subtotal * 0.1;
  if (promoCode === 'BLACKFRIDAY' && new Date().getMonth() === 10) discount += subtotal * 0.2;
  if (subtotal - discount < 0) discount = subtotal;

  const delivery = subtotal - discount >= 1000 ? 0 : 80;
  const order = {
    id: `ord-${++counter}`,
    customerId,
    items,
    subtotal,
    discount: Math.round(discount * 100) / 100,
    delivery,
    total: Math.round((subtotal - discount + delivery) * 100) / 100,
    createdAt: new Date().toISOString(),
    status: 'placed',
  };
  await db.saveOrder(order);
  await sendEmail(customer.email, TEXTS.orderSubject, `Сума: ${order.total} грн`);
  return order;
}
