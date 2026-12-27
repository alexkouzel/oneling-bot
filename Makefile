.PHONY: run test

# Start the bot, with the settings in .env
run:
	docker compose up --build

# Run all tests
test:
	docker compose --file tests/compose.yaml run --build --rm tests; \
	result=$$?; docker compose --file tests/compose.yaml down; exit $$result
