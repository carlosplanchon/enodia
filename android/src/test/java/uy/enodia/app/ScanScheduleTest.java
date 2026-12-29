package uy.enodia.app;

import org.junit.Test;
import static org.junit.Assert.assertEquals;

public class ScanScheduleTest {
    @Test public void limitedRequestsDoNotSpendTheQuotaInABurst() {
        var schedule = new ScanSchedule();
        for (long start = 0; start < 124_000; start += 31_000) {
            assertEquals(0, schedule.remaining(start, true));
            schedule.record(start, true);
            assertEquals(1, schedule.remaining(start + 30_999, true));
        }
        assertEquals(1, schedule.remaining(123_999, true));
        assertEquals(0, schedule.remaining(124_000, true));
    }

    @Test public void fastModeBacksOffAndRecoversAfterARejectedRequest() {
        var schedule = new ScanSchedule();
        schedule.record(0, false);
        assertEquals(10_000, schedule.remaining(0, false));
        schedule.record(10_000, false);
        assertEquals(20_000, schedule.remaining(10_000, false));
        schedule.record(30_000, true);
        assertEquals(5_000, schedule.remaining(30_000, false));
        assertEquals(31_000, schedule.remaining(30_000, true));
    }
}
