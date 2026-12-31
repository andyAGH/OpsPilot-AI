package lab;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class BankTest {
    @Autowired TestRestTemplate http;
    static final String URL = "http://127.0.0.1:{port}/api/v1/portfolios/{id}/valuation";
    @org.springframework.boot.test.web.server.LocalServerPort int port;

    @Test void valuesAllPortfolios() {
        for (int i = 0; i < 100; i++) {
            String id = "PF-" + (10001 + i);
            var result = http.getForObject(URL, PortfolioController.Valuation.class, port, id);
            assertThat(result.portfolioId()).isEqualTo(id);
            assertThat(result.currency()).isEqualTo("SGD");
            assertThat(result.holdingsCount()).isEqualTo(2);
            assertThat(result.totalMarketValue()).isEqualByComparingTo(
                java.math.BigDecimal.valueOf(188500L + 1250L * i, 2));
        }
    }

    @Test void missingPortfolio() {
        assertThat(http.getForEntity(URL, String.class, port, "PF-99999")
            .getStatusCode().value()).isEqualTo(404);
    }
}
