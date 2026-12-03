# TaticAnalytics

TaticAnalytics turns football tracking data into player distance and top speed, ball possession by player and team, and player heatmaps. The Java core runs these calculations from the console or as a REST API. The Python computer-vision tools inspect video, calibrate the pitch, detect objects in a single frame, and export and validate tracking JSON from prepared observations.

**[Explore the documentation](docs/README.md)** · [Report a bug or request a feature](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues)

## Table of Contents

- [About the Project](#about-the-project)
  - [Built With](#built-with)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
- [Usage](#usage)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Contact](#contact)
- [Acknowledgments](#acknowledgments)

## About the Project

The [Java core](java_core/) ships with a sample match dataset. Its console app can export player stats to CSV, and its REST endpoints serve metrics for the bundled sample. The [CV pipeline](cv_pipeline/) provides tools for preparing and validating data against the [v1 tracking JSON contract](docs/README.md#tracking-json-v1-contract).

The desktop frontend is in development. The confirmed architecture uses JavaFX 21, FXML, and Scene Builder, with the desktop client calling the TaticAnalytics REST API over HTTP. [Frontend architecture decision (TA-87)](docs/README.md#frontend-architecture-decision-ta-87)

### Built With

- **Java 17, Maven, Spring Boot, Jackson, and JUnit 5** for the analytics engine, REST API, and Java tests. [Maven configuration](java_core/pom.xml)
- **Python 3.12, OpenCV, and Ultralytics YOLO** for video inspection, pitch calibration, and single-frame detection. [Python dependencies](cv_pipeline/requirements.in)

## Getting Started

### Prerequisites

- Git, JDK 17 or newer, and Maven for the Java core.
- Python 3.12 recommended for the optional computer-vision tools.

### Installation

Clone the repository and run the Java tests and API from `java_core`.

```bash
git clone https://github.com/joseeduardomarinho28-creator/TaticAnalytics.git
cd TaticAnalytics/java_core
mvn test
mvn spring-boot:run
```

The API listens on port `8080`. To use the computer-vision tools, follow the [Python 3.12 setup guide](cv_pipeline/README.md#instalação-limpa).

## Usage

With the server running, open this URL or run the command in a second terminal. It returns distance in meters and top speed in m/s and km/h for player 7 in the sample.

```bash
curl http://localhost:8080/api/v1/analytics/player/7/stats
```

On Windows PowerShell, use `curl.exe`. See [Running the Project](docs/README.md#running-the-project) for console and CSV usage and the [REST API reference](docs/README.md#rest-api) for possession, heatmaps, and query parameters.

## Roadmap

- [x] Validate analytics query parameters for possession and heatmaps. [TA-68](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/28)
- [ ] Set up the initial JavaFX desktop module. In progress. [TA-88](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/48)
- [ ] List players through the REST API. [Issue #34](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/34)
- [ ] Process real matches through the REST API. [Issue #41](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/41)
- [ ] Package the core as a reusable Java library. [Issue #46](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/46)

## Contributing

Open or pick up an issue, create a branch, and open a pull request describing the change and how you verified it. Run `mvn test` from `java_core` for Java changes, or follow the [CV test instructions](cv_pipeline/README.md#testes) for Python changes.

Update the [technical documentation](docs/README.md#maintaining-the-documentation) in the same pull request whenever behavior, APIs, data formats, or commands change.

## License

TaticAnalytics is available under the [MIT License](LICENSE).

## Contact

Use the project's official [GitHub issue tracker](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues) for questions, bug reports, and feature requests.

## Acknowledgments

This README is adapted from [Best-README-Template](https://github.com/othneildrew/Best-README-Template/blob/main/BLANK_README.md).
