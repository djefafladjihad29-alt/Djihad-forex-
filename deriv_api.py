import asyncio, json, websockets

class DerivAPI:
    def __init__(self, app_id):
        self.api_url = f"wss://ws.binaryws.com/websockets/v3?app_id={app_id}"
    async def authorize(self, token):
        self.ws = await websockets.connect(self.api_url)
        await self.ws.send(json.dumps({"authorize": token}))
        return await self.ws.recv()
    async def candles(self, req):
        await self.ws.send(json.dumps({"ticks_history": req['candles_selection'], "count": req['count'], "end": "latest", "style": "candles", "granularity": req['granularity']}))
        return json.loads(await self.ws.recv())
    async def buy(self, req):
        await self.ws.send(json.dumps({"buy": req['buy'], "price": req['amount'], "parameters": {"contract_type": req['contract_type'], "symbol": req['symbol'], "limit_order": req['limit_order']}}))
        return json.loads(await self.ws.recv())
    async def sell(self, req):
        await self.ws.send(json.dumps({"sell": req['sell']}))
        return json.loads(await self.ws.recv())

