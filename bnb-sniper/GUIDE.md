# BNB Chain sniper bot — user guide

The bot watches PancakeSwap for **brand-new tokens paired with BNB**, waits
until real liquidity is added, checks the token is not a scam, buys a small
amount, then sells automatically on take-profit, stop-loss or time limit.

## License (1 device)

- The bot works on **1 computer**. At first start it shows a **device code**
  (like `A1B2-C3D4-E5F6-0718`). Send it to your seller: you get an
  **activation key**, paste it in the window. Done, it is saved.
- On **another computer** the device code is different, so the bot stays
  **blocked** there. To unlock it, pay the **remaining balance** to your
  seller and send the new device code: you get a key for that computer too.
- Nothing is sent over the internet for this. It **never touches your wallet
  or your funds**.

## Install (Windows)

1. Install **Python 3.13** from python.org (tick **"Add python.exe to PATH"**). Python 3.15 does not work yet.
2. Extract the zip (right click > Extract all).
3. Double-click **`install.bat`**. Optionally paste the **private key of a
   wallet dedicated to the bot** (needed only for real trading: create a new
   wallet in MetaMask or Trust Wallet with a small amount of BNB). Never use
   your main wallet.
4. Double-click **`start.bat`**. The first time, send the device code to your
   seller and paste the activation key you get back.

The bot starts in **demo mode**: it uses real prices but spends nothing, and
shows what it would have bought and sold. Watch it for a while first.
To trade for real, set `dry_run: false` in `config.yaml`.

## Settings (`config.yaml`)

| Setting | Meaning |
|---|---|
| `dry_run` | `true` = demo, `false` = real trading |
| `buy_amount_bnb` | BNB spent per buy |
| `max_open_positions` | max tokens held at once |
| `min_liquidity_bnb` | pool size needed before buying (lower = more rug pulls) |
| `max_buy_tax_percent` / `max_sell_tax_percent` | max token tax accepted |
| `stop_loss_percent` | sells if the token drops this much |
| `trailing_activate_percent` / `trailing_distance_percent` | auto threshold (trailing stop): once up 20 %, the sell level follows the best price and sells if it drops 15 % from the top |
| `take_profit_percent` | fixed sell level (0 = off, the trailing stop takes the gains) |
| `max_hold_minutes` | sells after this time no matter what |
| `daily_loss_limit_bnb` | no more buys today after this loss |
| `rpc_url` | BNB Chain node (a private node such as NodeReal is faster) |

## Scam filter

Before every buy, the bot **simulates a buy and a sell back** on the
blockchain (no transaction, nothing spent). If the token can't be sold back
(honeypot) or takes too much tax, it is skipped. honeypot.is is used as a
second opinion when it knows the token.

## Risks — be honest with yourself

- New tokens are extremely risky. Many go to zero, some are rug pulls where
  the creator removes the liquidity **after** you bought: no filter can see
  that coming. Only use money you can afford to lose.
- Demo results are not a promise: real trades pay slippage and fees, and
  faster bots may buy before you.
- Keep the bot wallet small and separate. Anyone with its private key can
  empty it.
