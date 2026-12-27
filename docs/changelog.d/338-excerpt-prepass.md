Added
- Add a default-off excerpt pre-pass, `review.prepass.max_batches`. Before the packet
  is planned, the front of the unseen queue goes to `review.primary` in packet-size
  batches of title, source and excerpt; at most five marks per batch become preferred
  items like title shortlist picks, and the shortlist then offers only the titles
  beyond that window. Batches keep 65 s apart on Groq, check the managed deadline and
  a per-run token cap first, are skipped on failure without retry, never run on
  resume or under a persistent stage allowance, and do not spend a local request cap.
  At 0 the packet is unchanged. Refs #338.
