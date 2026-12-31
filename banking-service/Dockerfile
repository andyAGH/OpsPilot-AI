FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml .
COPY src src
RUN mvn -B -ntp package
FROM eclipse-temurin:21-jre
COPY --from=build /build/target/bank-1.0.jar /bank.jar
USER 10001
ENTRYPOINT ["java","-jar","/bank.jar"]
