// Smart Transit CI/CD: test -> build -> deploy -> smoke test.
// Runs on a Jenkins that talks to the host Docker daemon (see jenkins/).
// Every successful build redeploys the stack with version <VERSION>.<BUILD_NUMBER>,
// visible at http://localhost:8080 (header chips) and on each service's /version.
pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '20'))
        timeout(time: 30, unit: 'MINUTES')
    }

    environment {
        COMPOSE_PROJECT_NAME = 'transit'   // same project as a manual `docker compose up`: updates it in place
        IMAGE_TAG = "${env.BUILD_NUMBER}"
        DOCKER_BUILDKIT = '1'
    }

    stages {
        stage('Prepare') {
            steps {
                script {
                    env.APP_VERSION = "${readFile('VERSION').trim()}.${env.BUILD_NUMBER}"
                    currentBuild.displayName = "#${env.BUILD_NUMBER} v${env.APP_VERSION}"
                }
                sh 'git log -1 --pretty="Deploying %h: %s (%an)"'
                sh 'docker version --format "Docker {{.Server.Version}}" && docker compose version'
            }
        }

        stage('Unit tests') {
            parallel {
                stage('qr-service')         { steps { sh 'docker build --target test -t transit/qr-service:test services/qr-service' } }
                stage('booking-service')    { steps { sh 'docker build --target test -t transit/booking-service:test services/booking-service' } }
                stage('validation-service') { steps { sh 'docker build --target test -t transit/validation-service:test services/validation-service' } }
            }
        }

        stage('Build images') {
            steps {
                sh 'docker compose build'
                sh 'docker image ls "transit/*" --filter "reference=transit/*:${IMAGE_TAG}"'
            }
        }

        stage('Deploy') {
            steps {
                // Recreates only containers whose image or config changed; postgres/redis
                // volumes are untouched, so bookings and validations survive the update.
                sh 'docker compose up -d --remove-orphans --wait --wait-timeout 180'
                sh 'docker compose ps'
            }
        }

        stage('Smoke test') {
            steps {
                // Run inside the stack network; the script is piped in (no bind mounts needed).
                sh '''
                    docker run --rm -i --network ${COMPOSE_PROJECT_NAME}_default \
                      -e BASE_URL=http://gateway -e EXPECT_VERSION=${APP_VERSION} \
                      python:3.12-slim python - < scripts/smoke_test.py
                '''
            }
        }
    }

    post {
        success {
            echo "Deployed Smart Transit v${env.APP_VERSION}: app http://localhost:8080, Grafana http://localhost:3000"
        }
        failure {
            sh 'docker compose ps || true'
            sh 'docker compose logs --tail=80 booking-service validation-service qr-service gateway || true'
        }
        always {
            // Keep the last few build tags, drop older ones to save disk.
            sh '''
                for repo in qr-service booking-service validation-service gateway prometheus grafana; do
                  docker image ls "transit/$repo" --format '{{.Tag}}' | grep -E '^[0-9]+$' | sort -rn | tail -n +4 \
                    | xargs -r -I{} docker image rm "transit/$repo:{}" >/dev/null 2>&1 || true
                done
            '''
        }
    }
}
