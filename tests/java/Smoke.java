import java.net.Socket;
import java.nio.charset.StandardCharsets;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.wait.strategy.AbstractWaitStrategy;

class Smoke {
    static GenericContainer<?> redis() {
        return new GenericContainer<>("redis:7-bookworm").withExposedPorts(6379)
            .waitingFor(new AbstractWaitStrategy() {
                protected void waitUntilReady() {
                    for (int i = 0; i < 60; i++) {
                        try (var socket = new Socket(waitStrategyTarget.getHost(),
                                waitStrategyTarget.getMappedPort(6379))) {
                            socket.setSoTimeout(2000);
                            socket.getOutputStream().write("PING\r\n".getBytes(StandardCharsets.US_ASCII));
                            if (new String(socket.getInputStream().readNBytes(7),
                                    StandardCharsets.US_ASCII).equals("+PONG\r\n")) return;
                        } catch (java.io.IOException ignored) {}
                        try {
                            Thread.sleep(500);
                        } catch (InterruptedException e) {
                            throw new IllegalStateException(e);
                        }
                    }
                    throw new IllegalStateException("Redis unavailable");
                }
            });
    }

    public static void main(String[] args) {
        try (var first = redis(); var second = redis()) {
            first.start();
            second.start();
            if (first.getMappedPort(6379).equals(second.getMappedPort(6379))) {
                throw new IllegalStateException("Mapped port collision");
            }
        }
    }
}
