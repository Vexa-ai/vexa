- **The credential broker's readiness check stays cheap with large stores.** It asked which key the stored rows are
  under by reading every row, saved bot profiles included, every few seconds. The local store now keeps an index of
  the key, made when the store is opened, and the check reads only that.
