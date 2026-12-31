package lab;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest(properties = "management.server.port=0", webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@org.springframework.boot.test.autoconfigure.actuate.observability.AutoConfigureObservability
class BankTest {
    @Autowired TestRestTemplate http;
    static final String URL = "http://127.0.0.1:{port}/api/v1/portfolios/{id}/valuation";
    @org.springframework.boot.test.web.server.LocalServerPort int port;

    @org.springframework.boot.test.web.server.LocalManagementPort int managementPort;

    @Test void metricsAreOnTheManagementListenerOnly() {
        http.getForObject(URL, String.class, port, "PF-10001");
        String endpoint = "http://127.0.0.1:{port}/actuator/";
        assertThat(http.getForObject(endpoint + "prometheus", String.class, managementPort))
            .contains("http_server_requests_seconds_bucket", "hikaricp_connections_active");
        assertThat(http.getForEntity(endpoint + "prometheus", String.class, port)
            .getStatusCode().value()).isEqualTo(404);
        assertThat(http.getForEntity(endpoint + "env", String.class, managementPort)
            .getStatusCode().value()).isEqualTo(404);
    }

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
