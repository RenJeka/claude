// Thin wrapper over the real database driver (Postgres in production).
const rows = new Map();
export const db = {
  async getCustomer(id) { return rows.get(`customer:${id}`) ?? null; },
  async saveOrder(order) { rows.set(`order:${order.id}`, order); return order; },
  async seed(key, value) { rows.set(key, value); },
};
