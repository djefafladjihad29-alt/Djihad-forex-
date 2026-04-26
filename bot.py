import asyncio
import pandas as pd
import numpy as np
from datetime import datetime
from deriv_api import DerivAPI

# --- الإعدادات (نفس الـ Backtest تمامًا) ---
APP_ID = '336ujwlqNPEeVUIcHcC2G'
TOKEN = 'pat_a4dc38725fd66cba5f05096de5905e31db2fea5ec58fa64403653f91ecbf9813'
SYMBOLS = ['frxEURUSD', 'frxGBPUSD']

NET_LOSS_LIMIT = 100.0
NET_PROFIT_TARGET = 200.0
MAX_LOT_LIMIT = 1.0
MIN_SL_PIPS = 6.0
PIP_VALUE_PER_LOT = 10.0
COMM_PER_LOT_ROUND_TURN = 5.0

# هامش أمان صغير جدًا (للتعويض عن السبريد والانزلاق في الواقع)
# هذا هو أقرب حل لجعل النتائج قريبة جدًا من الـ Backtest
SPREAD_SLIPPAGE_BUFFER = 0.4   # يمكنك تجربة 0.3 أو 0.5

def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

async def trade_logic(api, symbol):
    print(f"🚀 الروبوت يعمل على {symbol} - هدف: خسارة 100$ | ربح 200$ (مطابق للباكتست قدر الإمكان)")
    active_id = None

    while True:
        try:
            r = await api.candles({'candles_selection': symbol, 'count': 400, 'granularity': 60})
            df = pd.DataFrame(r['candles'])
            df['TS'] = pd.to_datetime(df['epoch'], unit='s')
            df['Time'] = df['TS'].dt.strftime('%H:%M')
            df[['H', 'L', 'C']] = df[['high', 'low', 'close']].astype(float)
            
            now_str = datetime.utcnow().strftime('%H:%M')

            # الإغلاق الإجباري عند 15:30
            if now_str >= '15:30' and active_id:
                await api.sell({'sell': active_id})
                print(f"🛑 إغلاق إجباري لـ {symbol} عند 15:30")
                active_id = None
                await asyncio.sleep(60)
                continue

            # منطق الصندوق (نفس الباكتست حرفياً)
            morning = df[(df['Time'] >= '06:00') & (df['Time'] <= '09:00')]
            if morning.empty:
                await asyncio.sleep(60)
                continue

            morning['Range'] = morning['H'] - morning['L']
            lon_time = morning.groupby('Time')['Range'].mean().idxmax()
            start_b = (pd.to_datetime(lon_time) + pd.Timedelta(hours=1)).strftime('%H:%M')
            end_b = (pd.to_datetime(start_b) + pd.Timedelta(minutes=5)).strftime('%H:%M')
            
            box_data = df[(df['Time'] >= start_b) & (df['Time'] < end_b)]
            if box_data.empty:
                await asyncio.sleep(60)
                continue

            h_b = box_data['H'].max()
            l_b = box_data['L'].min()
            mid = (h_b + l_b) / 2

            if end_b <= now_str < '14:30' and not active_id:
                df['RSI'] = calculate_rsi(df['C']).shift(1)
                df['EMA200'] = df['C'].ewm(span=200, adjust=False).mean().shift(1)
                
                row = df.iloc[-1]
                prev_row = df.iloc[-3]
                lb = df.iloc[-15:-1]

                has_fvg_l = row['L'] > prev_row['H']
                has_fvg_s = row['H'] < prev_row['L']
                
                is_div_l = ((row['L'] < lb['L'].min() and row['RSI'] > lb['RSI'].min()) or 
                           (row['L'] > lb['L'].min() and row['RSI'] < lb['RSI'].min()))
                is_div_s = ((row['H'] > lb['H'].max() and row['RSI'] < lb['RSI'].max()) or 
                           (row['H'] < lb['H'].max() and row['RSI'] > lb['RSI'].max()))

                if not ((has_fvg_l and is_div_l) or (has_fvg_s and is_div_s)):
                    await asyncio.sleep(60)
                    continue

                # ==================== LONG ====================
                if row['H'] >= h_b + 0.0001 and row['C'] > row['EMA200']:
                    raw_sl_pips = ((h_b + 0.0001) - mid) * 10000
                    actual_sl_pips = max(raw_sl_pips, MIN_SL_PIPS)
                    
                    eff_sl = actual_sl_pips + SPREAD_SLIPPAGE_BUFFER
                    
                    lot = min(NET_LOSS_LIMIT / (eff_sl * PIP_VALUE_PER_LOT + COMM_PER_LOT_ROUND_TURN), MAX_LOT_LIMIT)
                    
                    if lot >= 0.01:
                        # حساب TP مطابق للباكتست
                        tp = (h_b + 0.0001) + (NET_PROFIT_TARGET + COMM_PER_LOT_ROUND_TURN * lot) / (PIP_VALUE_PER_LOT * lot) / 10000 + (SPREAD_SLIPPAGE_BUFFER / 10000)
                        sl = (h_b + 0.0001) - (actual_sl_pips / 10000)
                        
                        order = await api.buy({
                            'buy': 1, 
                            'amount': round(lot, 2), 
                            'symbol': symbol, 
                            'contract_type': 'CALL',
                            'limit_order': {'stop_loss': round(sl, 5), 'take_profit': round(tp, 5)}
                        })
                        active_id = order['buy']['contract_id']
                        print(f"✅ LONG {symbol} | Lot: {lot:.2f} | SL: {actual_sl_pips:.1f} pips | Buffer: {SPREAD_SLIPPAGE_BUFFER:.1f}")

                # ==================== SHORT ====================
                elif row['L'] <= l_b - 0.0001 and row['C'] < row['EMA200']:
                    raw_sl_pips = (mid - (l_b - 0.0001)) * 10000
                    actual_sl_pips = max(raw_sl_pips, MIN_SL_PIPS)
                    
                    eff_sl = actual_sl_pips + SPREAD_SLIPPAGE_BUFFER
                    
                    lot = min(NET_LOSS_LIMIT / (eff_sl * PIP_VALUE_PER_LOT + COMM_PER_LOT_ROUND_TURN), MAX_LOT_LIMIT)
                    
                    if lot >= 0.01:
                        tp = (l_b - 0.0001) - (NET_PROFIT_TARGET + COMM_PER_LOT_ROUND_TURN * lot) / (PIP_VALUE_PER_LOT * lot) / 10000 - (SPREAD_SLIPPAGE_BUFFER / 10000)
                        sl = (l_b - 0.0001) + (actual_sl_pips / 10000)
                        
                        order = await api.buy({
                            'buy': 1, 
                            'amount': round(lot, 2), 
                            'symbol': symbol, 
                            'contract_type': 'PUT',
                            'limit_order': {'stop_loss': round(sl, 5), 'take_profit': round(tp, 5)}
                        })
                        active_id = order['buy']['contract_id']
                        print(f"✅ SHORT {symbol} | Lot: {lot:.2f} | SL: {actual_sl_pips:.1f} pips | Buffer: {SPREAD_SLIPPAGE_BUFFER:.1f}")

            await asyncio.sleep(60)
        except Exception as e:
            print(f"⚠️ خطأ في {symbol}: {e}")
            await asyncio.sleep(15)

async def run():
    api = DerivAPI(app_id=APP_ID)
    await api.authorize(TOKEN)
    await asyncio.gather(*(trade_logic(api, s) for s in SYMBOLS))

if __name__ == '__main__':
    asyncio.run(run())
