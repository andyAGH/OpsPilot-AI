package lab;

import java.math.BigDecimal;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@SpringBootApplication
public class Bank {
    public static void main(String[] args) {
        SpringApplication.run(Bank.class, args);
    }
}

@RestController
class PortfolioController {
    private final JdbcTemplate jdbc;

    PortfolioController(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    record Valuation(String portfolioId, String currency, BigDecimal totalMarketValue, int holdingsCount) {}

    @GetMapping("/api/v1/portfolios/{id}/valuation")
    Valuation value(@PathVariable String id) {
        return jdbc.query("""
            SELECT SUM(h.quantity * p.price) AS total, COUNT(*) AS positions
            FROM holding h JOIN security_price p ON h.symbol = p.symbol
            WHERE h.portfolio_id = ?
            GROUP BY h.portfolio_id
            """, (rs, row) -> new Valuation(id, "SGD", rs.getBigDecimal("total"),
                    rs.getInt("positions")), id)
            .stream().findFirst()
            .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }
}
