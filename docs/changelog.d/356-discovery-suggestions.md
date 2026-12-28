Fixed
- Weekly source discovery no longer fails the job when none of the model's suggestions is a working feed; rejected suggestions are counted as `invalid_suggestion`, while a retained pending feed that stops working still fails. A suggested HTML page or missing path now falls back to the feed the site itself announces. Refs #356.
