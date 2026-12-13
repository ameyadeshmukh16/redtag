# RedTag: 3-minute video script

Live site: https://8080-d-555850507448616c56376c4a.proxy.boxlite.ai
Speaking pace: about 150 words per minute. Each block lists what to do and what to say.

## Before you press record
- Open the live site in a fresh browser window at 1920x1080 (or 1280x800), with the zoom at 100%. Sound off in the app.
- Open a second tab with the deck PDF on slide 7 ("Measured, not claimed").
- The engine was reset at 20:16 and is clean. If you do a practice take, tell Claude before the real take: the approved fix stays on Medusa, so the engine has to be reset (about 20 s).
- Have a name ready for the approval field (for example "Store manager").
- Waits to expect: the scan takes about 5 s, the AI draft 6 to 10 s, and apply plus re-test about 15 to 20 s. Keep talking through them.

## 0:00-0:15 · Hook (Offers screen)
**Do:** Start on the Offers screen. Point at the two offers.
**Say:** "Every promotion here is correct on its own: buy 2 get 1 free, and ₹300 off orders of ₹1,500 or more. The money leaks through the combination. RedTag finds those combinations, proves them on the real engine, here Medusa v2, and fixes them without breaking what you intended."

## 0:15-0:45 · Live test (step 2)
**Do:** Start the live test. Let the scan run on screen.
**Say:** "RedTag first probes Medusa to learn how it really behaves: does the threshold check the total before or after the free item, in which order are promotions applied. Then it searches: every basket within the bounds, plus a Z3 solver model of the promotions, plus attack ideas from an LLM. Every candidate runs in a real Medusa cart. The engine is the only source of truth for money."

## 0:45-1:20 · The leak (step 3)
**Do:** Open the leak screen. Point at the two receipts, then open **Show evidence** for a second.
**Say:** "Here's what it found. Three lotions: the customer should pay ₹1,000. Medusa charged ₹700. Medusa checks the ₹1,500 threshold before taking off the free lotion, so both offers apply and every order like this loses ₹50 after the cost of goods. This is Medusa's own receipt, with the raw request and response as evidence, not a model's guess."

## 1:20-2:05 · Fix and prove (step 4)
**Do:** Click **Find a fix**. While the AI drafts, keep talking. When the suggestion shows, point at the change and the "model prediction, not engine evidence" box. Type the name, click **Approve & prove it on Medusa**.
**Say:** "An LLM drafts a fix: raise the threshold to ₹2,000. Its prediction is labelled as a prediction. Nothing changes on the store until a person approves. If I reject a draft, that's recorded too. I approve, and RedTag applies it to Medusa and re-tests: the leaking basket must now pass, and the orders that should get the discount must still get it. If the re-test breaks an expected discount, the change is rolled back automatically."

## 2:05-2:35 · Verdict and report (step 5)
**Do:** On the verdict, point at each row from top to bottom. Click **Open the full report** and scroll to the coverage matrix.
**Say:** "The leaking basket now pays ₹1,000. Three expected orders still pass. Every basket up to six units cleared on Medusa, and the Z3 solver finds none that lose money. Only then does the report call it exhaustive, within the modelled subset and stated bounds; otherwise it says heuristic. And it lists what it did not check."

## 2:35-3:00 · Proof and close (deck slide 7)
**Do:** Switch to the deck tab, slide 7.
**Say:** "We measure the model against the engine: 29 out of 29 sampled baskets agree. In an in-flight test, 130 carts held a 100-use code and checked out at once; Medusa allowed exactly 100. RedTag sits before release, like a test gate for promotions. Found on the engine. Fixed without breaking intent. Re-checked within stated bounds."

## After recording
- Tell Claude. Claude resets the engine so the live demo is clean for the judges.
