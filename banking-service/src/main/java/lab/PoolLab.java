package lab;

import com.zaxxer.hikari.HikariDataSource;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
@Profile("pool-lab")
@EnableScheduling
class PoolLab {
    private static final Logger log = LoggerFactory.getLogger(PoolLab.class);
    private final HikariDataSource pool;
    private final Path marker = Path.of("/tmp/inc001");
    private boolean used;

    PoolLab(HikariDataSource pool) { this.pool = pool; }

    private void sample() {
        var stats = pool.getHikariPoolMXBean();
        if (stats != null) {
            log.info("POOL active={} idle={} waiting={} max={}", stats.getActiveConnections(),
                stats.getIdleConnections(), stats.getThreadsAwaitingConnection(), pool.getMaximumPoolSize());
        }
    }

    @Scheduled(fixedDelay = 1000)
    void poll() throws Exception {
        sample();
        if (used || !Files.deleteIfExists(marker)) return;
        used = true;
        if (!"jdbc:postgresql://db:5432/bank".equals(pool.getJdbcUrl())
                || pool.getMaximumPoolSize() != 10 || pool.getConnectionTimeout() != 6000) {
            throw new IllegalStateException("Unexpected lab configuration");
        }
        List<Connection> held = new ArrayList<>();
        try {
            long deadline = System.nanoTime() + 8_000_000_000L;
            for (int i = 0; i < 10; i++) {
                if (System.nanoTime() > deadline) throw new SQLException("Acquisition budget exceeded");
                held.add(pool.getConnection());
            }
            for (int i = 0; i < 15; i++) {
                sample();
                Thread.sleep(1000);
            }
        } finally {
            for (Connection c : held) {
                try { c.close(); }
                catch (SQLException e) { log.error("Connection close failed", e); }
            }
            sample();
        }
    }
}
