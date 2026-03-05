# Use an official Python runtime as a parent image
FROM python:3.9-bullseye

# Set the working directory in the container
WORKDIR /app

# Install curl
RUN rm -rf /var/lib/apt/lists/* && apt-get update && apt-get install -y --fix-missing curl

# Install kubectl
RUN curl -LO https://storage.googleapis.com/kubernetes-release/release/$(curl -s https://storage.googleapis.com/kubernetes-release/release/stable.txt)/bin/linux/amd64/kubectl
RUN chmod +x ./kubectl
RUN mv ./kubectl /usr/local/bin

# Copy the dependencies file to the working directory
COPY requirements-agent.txt .

# Install any needed packages specified in requirements.txt
RUN pip install --no-cache-dir -r requirements-agent.txt

# Copy the content of the local src directory to the working directory
COPY src/agent/main.py .
COPY src/agent/system_prompt.md .

# Make port 5000 available to the world outside this container
EXPOSE 5000

# Run main.py when the container launches
CMD ["python", "main.py"]
