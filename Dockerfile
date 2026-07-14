FROM robustadev/holmes:0.35.0

WORKDIR /app

# Drop in the Spinnaker shim router
COPY server_extension.py /app/server_extension.py

# Drop in the custom entrypoint that wires it all together
COPY holmes_custom.py /app/holmes_custom.py

ENTRYPOINT ["python", "holmes_custom.py"]
