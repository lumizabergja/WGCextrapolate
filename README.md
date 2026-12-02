# FG RTX 5060 Ti — V133 original pacing

The full source archive is in this branch, SHA-256 fea09eda8bac77d2c1f316b2f727bf633ae00c77e8ea5f5f86d2ba4a9ad98fd5. AppVeyor extracts it, compiles and runs source, shader and pacing tests, and publishes the full Windows package. Existing V133 scheduler, NvFBC, NvOFA, Reflex and supplied INI are unchanged. Specialized shader PSOs, reused motion samples and whole-program optimization are experimental. No measured GPU latency claims. See OPTIMIZATION-NOTES.txt in the archive.
