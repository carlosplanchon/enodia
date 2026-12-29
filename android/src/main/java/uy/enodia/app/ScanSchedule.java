package uy.enodia.app;

/** Pace foreground requests under Android's four-scans-in-two-minutes quota. */
final class ScanSchedule {
    private static final long LIMITED_INTERVAL_MS = 31_000;
    private static final long FAST_INTERVAL_MS = 5_000;
    private static final long MAX_RETRY_MS = 20_000;

    private long lastRequest = -1;
    private long fastInterval = FAST_INTERVAL_MS;

    long remaining(long now, boolean limited) {
        if (lastRequest < 0) return 0;
        long interval = limited ? LIMITED_INTERVAL_MS : fastInterval;
        return Math.max(0, interval - (now - lastRequest));
    }

    void record(long now, boolean accepted) {
        lastRequest = now;
        fastInterval = accepted ? FAST_INTERVAL_MS : Math.min(fastInterval * 2, MAX_RETRY_MS);
    }
}
