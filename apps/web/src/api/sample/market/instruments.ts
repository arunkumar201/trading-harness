import { toKey } from "@/lib/instrument";
import type { Instrument } from "../../types";

/** Real companies, invented prices. `price` is where a symbol's made-up history starts, in rupees. */
export interface SampleInstrument extends Instrument {
  price: number;
  /** Standard deviation of the symbol's own daily move. */
  volatility: number;
}

type Row = readonly [symbol: string, name: string, price: number, volatility?: number];

const BY_SECTOR: Record<string, readonly Row[]> = {
  "Financial Services": [
    ["HDFCBANK", "HDFC Bank", 820, 0.009],
    ["ICICIBANK", "ICICI Bank", 960, 0.01],
    ["SBIN", "State Bank of India", 610],
    ["KOTAKBANK", "Kotak Mahindra Bank", 1760, 0.01],
    ["AXISBANK", "Axis Bank", 930],
    ["INDUSINDBK", "IndusInd Bank", 1080, 0.016],
    ["BAJFINANCE", "Bajaj Finance", 690, 0.014],
    ["BAJAJFINSV", "Bajaj Finserv", 1540, 0.013],
    ["HDFCLIFE", "HDFC Life Insurance", 640],
    ["SBILIFE", "SBI Life Insurance", 1330],
    ["PFC", "Power Finance Corporation", 280, 0.016],
    ["BANKBARODA", "Bank of Baroda", 195, 0.014],
  ],
  "Information Technology": [
    ["TCS", "Tata Consultancy Services", 3250, 0.009],
    ["INFY", "Infosys", 1480, 0.01],
    ["HCLTECH", "HCL Technologies", 1120],
    ["WIPRO", "Wipro", 245],
    ["TECHM", "Tech Mahindra", 1170, 0.013],
    ["PERSISTENT", "Persistent Systems", 3400, 0.016],
  ],
  "Oil Gas & Fuels": [
    ["RELIANCE", "Reliance Industries", 1210, 0.01],
    ["ONGC", "Oil and Natural Gas Corporation", 175, 0.013],
    ["BPCL", "Bharat Petroleum Corporation", 230, 0.014],
    ["IOC", "Indian Oil Corporation", 105, 0.013],
    ["GAIL", "GAIL India", 125, 0.013],
    ["COALINDIA", "Coal India", 290, 0.012],
  ],
  "Fast Moving Consumer Goods": [
    ["ITC", "ITC", 385, 0.008],
    ["HINDUNILVR", "Hindustan Unilever", 2480, 0.008],
    ["NESTLEIND", "Nestle India", 1130, 0.009],
    ["BRITANNIA", "Britannia Industries", 4550, 0.01],
    ["TATACONSUM", "Tata Consumer Products", 860],
    ["DABUR", "Dabur India", 540, 0.009],
    ["GODREJCP", "Godrej Consumer Products", 1010],
  ],
  Automobile: [
    ["MARUTI", "Maruti Suzuki India", 9600, 0.01],
    ["M&M", "Mahindra & Mahindra", 1420, 0.013],
    ["BAJAJ-AUTO", "Bajaj Auto", 4700, 0.012],
    ["EICHERMOT", "Eicher Motors", 3500, 0.012],
    ["HEROMOTOCO", "Hero MotoCorp", 3050, 0.012],
    ["TVSMOTOR", "TVS Motor Company", 1390, 0.013],
  ],
  Healthcare: [
    ["SUNPHARMA", "Sun Pharmaceutical Industries", 1060, 0.01],
    ["CIPLA", "Cipla", 1090],
    ["DRREDDY", "Dr. Reddy's Laboratories", 1040],
    ["DIVISLAB", "Divi's Laboratories", 3500, 0.013],
    ["APOLLOHOSP", "Apollo Hospitals Enterprise", 4750, 0.012],
    ["MAXHEALTH", "Max Healthcare Institute", 640, 0.014],
  ],
  "Metals & Mining": [
    ["TATASTEEL", "Tata Steel", 120, 0.014],
    ["JSWSTEEL", "JSW Steel", 760, 0.013],
    ["HINDALCO", "Hindalco Industries", 470, 0.014],
  ],
  "Capital Goods": [
    ["LT", "Larsen & Toubro", 2350, 0.01],
    ["SIEMENS", "Siemens", 2900, 0.014],
    ["BEL", "Bharat Electronics", 135, 0.015],
    ["HAL", "Hindustan Aeronautics", 2050, 0.017],
  ],
  Power: [
    ["NTPC", "NTPC", 235, 0.011],
    ["POWERGRID", "Power Grid Corporation of India", 205, 0.01],
    ["TATAPOWER", "Tata Power Company", 260, 0.015],
  ],
  "Consumer Goods & Retail": [
    ["TITAN", "Titan Company", 2850],
    ["TRENT", "Trent", 1980, 0.018],
    ["ASIANPAINT", "Asian Paints", 2750, 0.01],
    ["HAVELLS", "Havells India", 1290, 0.012],
  ],
  "Construction Materials": [
    ["ULTRACEMCO", "UltraTech Cement", 8300, 0.01],
    ["GRASIM", "Grasim Industries", 1780, 0.011],
    ["AMBUJACEM", "Ambuja Cements", 430, 0.014],
  ],
  Telecommunication: [
    ["BHARTIARTL", "Bharti Airtel", 860, 0.01],
    ["INDUSTOWER", "Indus Towers", 190, 0.016],
  ],
};

const DEFAULT_VOLATILITY = 0.011;

/** One listing for each company, the NSE one. What counts the whole market counts these. */
export const COMPANIES: readonly SampleInstrument[] = Object.entries(BY_SECTOR).flatMap(
  ([sector, rows]) =>
    rows.map(([symbol, name, price, volatility = DEFAULT_VOLATILITY]) => ({
      symbol,
      name,
      sector,
      exchange: "NSE",
      isin: null,
      price,
      volatility,
    })),
);

/** Every company trades on both exchanges, NSE first. The history builder relies on that order. */
export const INSTRUMENTS: readonly SampleInstrument[] = [
  ...COMPANIES,
  ...COMPANIES.map((company) => ({
    ...company,
    symbol: toKey(`BSE:${company.symbol}`),
    exchange: "BSE",
  })),
];
