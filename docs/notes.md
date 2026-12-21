# Notes

The `lumo-lite` model works well for conversations, is much cheaper and - unless Proton is under heavy load - is quick to answer.

## Estimated cost

Using `lumo-lite` with 15 entities, weather and to-do lists, asking 10 questions (device control, forecast etc) results in this usage:

```
Uncached input: 11.2k
Cached input: 40.3k
Output: 638
Balance used: less than 0.01 credits
```

(As reported by Lumo on the "API Usage & Balance" page)

This is an example from my setup and only intended as a guide - your setup will differ!
