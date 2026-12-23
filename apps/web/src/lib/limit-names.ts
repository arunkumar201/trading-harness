/** What each risk limit is called on the screen, by its name in the API. */
export const LIMIT_NAMES: Record<string, string> = {
  max_daily_loss: "Loss this session",
  max_drawdown_pct: "Fall from the highest equity",
  max_position_pct: "Largest stock",
  max_sector_pct: "Largest sector",
  max_gross_exposure_pct: "All holdings and waiting buys",
  max_open_positions: "Stocks held or being bought",
  max_auto_fills_per_strategy: "Automatic fills of one strategy",
  max_order_value: "Value of one order",
  max_quantity: "Shares in one order",
  price_collar_pct: "Limit price away from its reference",
  circuit_band_pct: "Price away from the last close",
  tick_size: "Smallest price step",
  max_orders_per_second: "New orders in one second",
  max_price_age_sessions: "Sessions that prices may be behind",
};
