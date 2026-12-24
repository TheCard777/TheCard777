# BNB Chain sniper bot — user guide

The bot watches PancakeSwap for **brand-new tokens paired with BNB**, waits
until real liquidity is added, checks the token is not a scam, buys a small
amount, then sells automatically on take-profit, stop-loss or time limit.

## License terms (read before using)

- Your license works on **1 device** (computer).
- If the bot is started on **another device** with the same license key, that
  other device is **blocked** with a message. The first device keeps working.
- To use it on more devices, pay the **remaining balance** to your seller:
  they unlock your license and the new device works right away.
- Changed computer? Ask your seller to move the license to the new one.
- The license check only sends your license key and an anonymous device
  fingerprint. A block **never touches your wallet or your funds**: the bot
  just stops buying (open positions are still sold normally).

## Install (Windows: use Git Bash, like for other bots)

1. Extract the zip (right click > Extract all).
2. In the extracted folder, run `./install.sh`.
3. Paste your **license key**. For real trading, paste the **private key of a
   wallet dedicated to the bot** (create a new wallet in MetaMask or Trust
   Wallet, fund it with a small amount of BNB). Never use your main wallet.
4. Run `./start.sh`.

The bot starts in **demo mode**: it uses real prices but spends nothing, and
shows what it would have bought and sold. Watch it for a while first.

## Settings (`config.yaml`)

| Setting | Meaning |
|---|---|
| `dry_run` | `true` = demo, `false` = real trading |
| `buy_amount_bnb` | BNB spent per buy |
| `max_open_positions` | max tokens held at once |
| `min_liquidity_bnb` | pool size needed before buying (lower = more rug pulls) |
| `max_buy_tax_percent` / `max_sell_tax_percent` | max token tax accepted |
| `take_profit_percent` / `stop_loss_percent` | automatic sell levels |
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
