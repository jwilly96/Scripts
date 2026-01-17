"""
Indeed Job Scraper - Software Engineering Top Salaries
Scrapes Indeed.com for software engineering jobs and lists the highest paying positions.
"""

import requests
from bs4 import BeautifulSoup
import re
import time
from typing import List, Dict, Optional
from urllib.parse import urlencode

class IndeedJobScraper:
    def __init__(self):
        self.base_url = "https://www.indeed.com/jobs"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
    def parse_salary(self, salary_text: str) -> Optional[float]:
        """
        Parse salary text and return annualized amount.
        Handles various formats: $100K, $50-70K, $100,000, etc.
        """
        if not salary_text:
            return None
            
        # Remove common non-numeric characters
        salary_text = salary_text.upper().replace(',', '').replace('$', '')
        
        # Try to find salary numbers
        numbers = re.findall(r'(\d+\.?\d*)\s*K?', salary_text)
        
        if not numbers:
            return None
            
        # Convert to float
        salaries = []
        for num in numbers:
            value = float(num)
            # If it's in thousands format (e.g., "100K")
            if 'K' in salary_text:
                value *= 1000
            # If the number is less than 1000, assume it's in thousands
            elif value < 1000:
                value *= 1000
            salaries.append(value)
        
        # Handle ranges by taking the average
        if len(salaries) >= 2:
            return sum(salaries) / len(salaries)
        elif len(salaries) == 1:
            salary = salaries[0]
            # Convert hourly to annual (assuming 40 hours/week, 52 weeks)
            if 'HOUR' in salary_text or 'HR' in salary_text:
                salary *= 40 * 52
            # Convert monthly to annual
            elif 'MONTH' in salary_text:
                salary *= 12
            return salary
        
        return None
    
    def scrape_jobs(self, job_title: str = "software engineer", location: str = "", num_pages: int = 3) -> List[Dict]:
        """
        Scrape job listings from Indeed.
        
        Args:
            job_title: Job search query
            location: Location to search in
            num_pages: Number of pages to scrape
            
        Returns:
            List of job dictionaries with title, company, location, salary info
        """
        jobs = []
        
        for page in range(num_pages):
            # Build URL with parameters
            params = {
                'q': job_title,
                'l': location,
                'start': page * 10  # Indeed shows 10-15 results per page
            }
            
            url = f"{self.base_url}?{urlencode(params)}"
            
            print(f"Scraping page {page + 1}...")
            
            try:
                response = requests.get(url, headers=self.headers, timeout=10)
                response.raise_for_status()
                
                soup = BeautifulSoup(response.content, 'html.parser')
                
                # Find job cards (Indeed's structure may vary)
                job_cards = soup.find_all('div', class_=re.compile(r'job_seen_beacon|jobsearch-SerpJobCard'))
                
                if not job_cards:
                    # Try alternative selector
                    job_cards = soup.find_all('td', class_='resultContent')
                
                for card in job_cards:
                    try:
                        # Extract job title
                        title_elem = card.find('h2', class_=re.compile(r'jobTitle')) or card.find('a', class_=re.compile(r'jcs-JobTitle'))
                        if title_elem:
                            title = title_elem.get_text(strip=True)
                        else:
                            continue
                        
                        # Extract company name
                        company_elem = card.find('span', class_=re.compile(r'companyName'))
                        company = company_elem.get_text(strip=True) if company_elem else "N/A"
                        
                        # Extract location
                        location_elem = card.find('div', class_=re.compile(r'companyLocation'))
                        job_location = location_elem.get_text(strip=True) if location_elem else "N/A"
                        
                        # Extract salary information
                        salary_elem = card.find('span', class_=re.compile(r'salary-snippet|estimated-salary'))
                        if not salary_elem:
                            salary_elem = card.find('div', class_=re.compile(r'salary-snippet|metadata salary-snippet-container'))
                        
                        salary_text = salary_elem.get_text(strip=True) if salary_elem else None
                        salary_annual = self.parse_salary(salary_text) if salary_text else None
                        
                        # Extract job URL
                        job_link = title_elem.find('a') if title_elem else None
                        job_url = f"https://www.indeed.com{job_link['href']}" if job_link and job_link.get('href') else None
                        
                        job_data = {
                            'title': title,
                            'company': company,
                            'location': job_location,
                            'salary_text': salary_text or "Not listed",
                            'salary_annual': salary_annual,
                            'url': job_url
                        }
                        
                        jobs.append(job_data)
                        
                    except Exception as e:
                        print(f"Error parsing job card: {e}")
                        continue
                
                # Be respectful - add delay between requests
                time.sleep(2)
                
            except requests.RequestException as e:
                print(f"Error fetching page {page + 1}: {e}")
                continue
        
        return jobs
    
    def get_top_paying_jobs(self, jobs: List[Dict], top_n: int = 10) -> List[Dict]:
        """
        Filter and sort jobs by salary, returning top N paying positions.
        
        Args:
            jobs: List of job dictionaries
            top_n: Number of top paying jobs to return
            
        Returns:
            List of top paying jobs sorted by salary (highest first)
        """
        # Filter jobs with salary information
        jobs_with_salary = [job for job in jobs if job['salary_annual'] is not None]
        
        # Sort by salary (descending)
        sorted_jobs = sorted(jobs_with_salary, key=lambda x: x['salary_annual'], reverse=True)
        
        return sorted_jobs[:top_n]
    
    def display_jobs(self, jobs: List[Dict]):
        """Display job listings in a formatted manner."""
        if not jobs:
            print("\nNo jobs with salary information found.")
            return
        
        print(f"\n{'='*100}")
        print(f"TOP {len(jobs)} PAYING SOFTWARE ENGINEERING JOBS")
        print(f"{'='*100}\n")
        
        for i, job in enumerate(jobs, 1):
            salary_display = f"${job['salary_annual']:,.0f}/year" if job['salary_annual'] else "N/A"
            
            print(f"{i}. {job['title']}")
            print(f"   Company: {job['company']}")
            print(f"   Location: {job['location']}")
            print(f"   Salary: {salary_display} ({job['salary_text']})")
            if job['url']:
                print(f"   URL: {job['url']}")
            print()

def main():
    """Main function to run the scraper."""
    print("Indeed Job Scraper - Software Engineering Positions")
    print("-" * 60)
    
    # Get user input
    job_title = input("Enter job title (default: software engineer): ").strip() or "software engineer"
    location = input("Enter location (leave blank for all locations): ").strip()
    
    try:
        num_pages = int(input("Number of pages to scrape (default: 3): ").strip() or "3")
    except ValueError:
        num_pages = 3
    
    try:
        top_n = int(input("How many top paying jobs to display (default: 10): ").strip() or "10")
    except ValueError:
        top_n = 10
    
    print("\nStarting scrape...\n")
    
    # Create scraper and fetch jobs
    scraper = IndeedJobScraper()
    all_jobs = scraper.scrape_jobs(job_title=job_title, location=location, num_pages=num_pages)
    
    print(f"\nTotal jobs scraped: {len(all_jobs)}")
    print(f"Jobs with salary information: {sum(1 for job in all_jobs if job['salary_annual'] is not None)}")
    
    # Get and display top paying jobs
    top_jobs = scraper.get_top_paying_jobs(all_jobs, top_n=top_n)
    scraper.display_jobs(top_jobs)
    
    # Optional: Save to file
    save = input("\nSave results to file? (y/n): ").strip().lower()
    if save == 'y':
        filename = f"indeed_jobs_{int(time.time())}.txt"
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(f"TOP {len(top_jobs)} PAYING SOFTWARE ENGINEERING JOBS\n")
            f.write("=" * 100 + "\n\n")
            
            for i, job in enumerate(top_jobs, 1):
                salary_display = f"${job['salary_annual']:,.0f}/year" if job['salary_annual'] else "N/A"
                f.write(f"{i}. {job['title']}\n")
                f.write(f"   Company: {job['company']}\n")
                f.write(f"   Location: {job['location']}\n")
                f.write(f"   Salary: {salary_display} ({job['salary_text']})\n")
                if job['url']:
                    f.write(f"   URL: {job['url']}\n")
                f.write("\n")
        
        print(f"Results saved to {filename}")

if __name__ == "__main__":
    main()
