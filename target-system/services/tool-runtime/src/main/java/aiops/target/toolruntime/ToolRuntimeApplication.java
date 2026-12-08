package aiops.target.toolruntime;

import aiops.target.shared.web.RequestIdFilter;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Import;
import org.springframework.scheduling.annotation.EnableScheduling;

@SpringBootApplication
@EnableScheduling
@Import(RequestIdFilter.class)
public class ToolRuntimeApplication {

    public static void main(String[] args) {
        SpringApplication.run(ToolRuntimeApplication.class, args);
    }
}
