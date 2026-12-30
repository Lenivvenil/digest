Added
- Counter-evidence research can route queries to the opt-in `archive` source, which finds
  leads from other publishers among the reader's own feed items of the last 72 hours
  without HTTP requests or model calls; the single document read still supplies the
  evidence, and the run log reports archive and external lead counts. Refs #304.
